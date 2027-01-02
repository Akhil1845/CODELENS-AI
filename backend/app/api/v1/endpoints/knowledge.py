"""Shared RAG knowledge engine endpoints."""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess

import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_engine.orchestrator.graph import get_orchestrator
from backend.app.core.config import get_settings
from backend.app.core.rate_limit import (
    acquire_concurrency_slot,
    check_rate_limit,
    release_concurrency_slot,
)
from backend.app.database.session import get_db
from backend.app.dependencies.auth import get_accessible_project, get_current_user, require_roles
from backend.app.models.entities import ProjectMemoryRecord, User
from backend.app.schemas.api import (
    IndexingSummary,
    KnowledgeRetrieveRequest,
    OllamaPullRequest,
    ProjectScopedRequest,
    RetrievalResponse,
    validate_ollama_model_name,
)
from backend.app.services.orchestration_bridge import (
    BackendModuleCoordinator,
    resolve_project_workspace,
)
from knowledge_engine.service import get_knowledge_service
from shared.enums import UserRole

router = APIRouter(prefix="/knowledge", tags=["RAG Knowledge Engine"])
_coordinator = BackendModuleCoordinator()


@router.post("/ingest", response_model=IndexingSummary)
def ingest_project_knowledge(
    payload: ProjectScopedRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> IndexingSummary:
    project = get_accessible_project(
        db, payload.project_id, current_user, require_write=True
    )
    workspace = resolve_project_workspace(project)
    summary, docs_meta = get_knowledge_service().ingest_project_with_metadata(
        project.id, workspace
    )
    _coordinator.persist_knowledge_metadata(db, project.id, docs_meta)
    return summary


@router.post("/retrieve", response_model=RetrievalResponse)
def retrieve_project_knowledge(
    payload: KnowledgeRetrieveRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RetrievalResponse:
    project = get_accessible_project(db, payload.project_id, current_user)
    return get_knowledge_service().retrieve_context(
        project.id,
        payload.query,
        top_k=payload.top_k,
        use_reranker=payload.use_reranker,
        file_filter=payload.file_filter,
    )


@router.post("/{project_id}/reindex", response_model=IndexingSummary)
def reindex_project_knowledge(
    project_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> IndexingSummary:
    project = get_accessible_project(db, project_id, current_user, require_write=True)
    workspace = resolve_project_workspace(project)
    summary, docs_meta = get_knowledge_service().reindex_project_with_metadata(
        project.id, workspace
    )
    _coordinator.persist_knowledge_metadata(db, project.id, docs_meta)
    return summary


@router.delete("/{project_id}", response_model=dict)
def delete_project_knowledge(
    project_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    project = get_accessible_project(db, project_id, current_user, require_write=True)
    deleted = get_knowledge_service().delete_project_index(project.id)
    return {"project_id": project.id, "deleted_chunks": deleted}


@router.get("/ollama/models", response_model=dict)
async def list_ollama_models(_current_user: User = Depends(get_current_user)) -> dict:
    """Query the local Ollama daemon for installed models without fabricating availability."""
    base_url = get_settings().ollama_base_url.rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=4.0) as client:
            resp = await client.get(f"{base_url}/api/tags")
            resp.raise_for_status()
            data = resp.json()
        models = [
            {
                "name": m.get("name", ""),
                "size_bytes": m.get("size", 0),
                "modified_at": m.get("modified_at"),
            }
            for m in data.get("models", [])
            if isinstance(m, dict)
        ]
        return {"online": True, "base_url": base_url, "models": models, "error": None}
    except Exception as exc:
        return {
            "online": False,
            "base_url": base_url,
            "models": [],
            "error": f"Ollama unreachable ({type(exc).__name__}). Start Ollama locally to manage models.",
        }


_OLLAMA_PULL_CONCURRENCY_KEY = "ollama:pull:concurrent"


class MemoryCreateRequest(BaseModel):
    memory_type: str = Field(
        default="project",
        pattern="^(project|user|decision|bug_fix|preference)$",
    )
    title: str = Field(min_length=2, max_length=200)
    content: str = Field(min_length=1, max_length=20000)


class MemoryUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=200)
    content: str | None = Field(default=None, min_length=1, max_length=20000)
    memory_type: str | None = Field(
        default=None,
        pattern="^(project|user|decision|bug_fix|preference)$",
    )


def _detect_system_hardware() -> dict:
    cpu_count = os.cpu_count() or 1
    ram_gb: float | None = None
    try:
        if platform.system().lower() == "windows":
            import ctypes

            class _MemStatus(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = _MemStatus()
            stat.dwLength = ctypes.sizeof(_MemStatus)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):  # type: ignore[attr-defined]
                ram_gb = round(stat.ullTotalPhys / (1024**3), 2)
        else:
            with open("/proc/meminfo", encoding="utf-8") as fh:
                for line in fh:
                    if line.startswith("MemTotal:"):
                        kb = int(line.split()[1])
                        ram_gb = round(kb / (1024**2), 2)
                        break
    except Exception:
        ram_gb = None

    gpu_name: str | None = None
    vram_mb: int | None = None
    nvidia_smi = shutil.which("nvidia-smi")
    if nvidia_smi:
        try:
            proc = subprocess.run(  # noqa: S603
                [nvidia_smi, "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                first = proc.stdout.strip().splitlines()[0]
                parts = [p.strip() for p in first.split(",")]
                if parts:
                    gpu_name = parts[0]
                if len(parts) > 1 and parts[1].isdigit():
                    vram_mb = int(parts[1])
        except Exception:
            gpu_name = None

    return {
        "os": platform.system(),
        "cpu_cores": cpu_count,
        "ram_gb": ram_gb,
        "gpu_name": gpu_name,
        "vram_mb": vram_mb,
        "recommended_max_params": "7B+" if (vram_mb and vram_mb >= 8000) or (ram_gb and ram_gb >= 16) else "3B",
    }


@router.get("/ollama/hardware", response_model=dict)
def get_ollama_hardware(_current_user: User = Depends(get_current_user)) -> dict:
    return _detect_system_hardware()


@router.post("/ollama/pull", response_model=dict)
async def pull_ollama_model(
    payload: OllamaPullRequest,
    current_user: User = Depends(require_roles(UserRole.ADMIN, UserRole.OWNER)),
) -> dict:
    settings = get_settings()
    check_rate_limit(
        f"ollama:pull:{current_user.id}",
        limit=settings.ollama_pull_rate_limit,
        window_seconds=settings.ollama_pull_rate_limit_window_seconds,
    )
    model_name = payload.model
    base_url = settings.ollama_base_url.rstrip("/")
    lease = acquire_concurrency_slot(
        _OLLAMA_PULL_CONCURRENCY_KEY,
        limit=settings.ollama_pull_max_concurrent,
        ttl_seconds=int(settings.ollama_pull_timeout_seconds) + 60,
    )
    try:
        layer_completed: dict[str, float] = {}
        last_status = "success"
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(
                connect=10.0,
                read=min(120.0, settings.ollama_pull_timeout_seconds),
                write=10.0,
                pool=10.0,
            )
        ) as client:
            async with client.stream(
                "POST",
                f"{base_url}/api/pull",
                json={"name": model_name, "stream": True},
            ) as resp:
                if resp.status_code != 200:
                    raise HTTPException(
                        status_code=status.HTTP_502_BAD_GATEWAY,
                        detail=f"Ollama returned HTTP {resp.status_code}.",
                    )
                async for line in resp.aiter_lines():
                    stripped = line.strip()
                    if not stripped:
                        continue
                    try:
                        event = json.loads(stripped)
                    except json.JSONDecodeError:
                        continue
                    total = event.get("total")
                    completed = event.get("completed")
                    if isinstance(completed, (int, float)) and completed >= 0:
                        layer_key = str(event.get("digest") or "__default__")
                        layer_completed[layer_key] = max(
                            layer_completed.get(layer_key, 0.0), float(completed)
                        )
                    cumulative_completed = sum(layer_completed.values())
                    if (
                        (isinstance(total, (int, float)) and total > settings.ollama_pull_max_model_bytes)
                        or cumulative_completed > settings.ollama_pull_max_model_bytes
                    ):
                        raise HTTPException(
                            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                            detail="Model size exceeds configured maximum limit.",
                        )
                    if isinstance(event.get("status"), str) and event["status"]:
                        last_status = event["status"]
        return {
            "pulled": True,
            "model": model_name,
            "status": last_status,
        }
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to pull Ollama model '{model_name}': {type(exc).__name__}",
        ) from exc
    finally:
        release_concurrency_slot(lease)


@router.delete("/ollama/models/{model_name:path}", response_model=dict)
async def delete_ollama_model(
    model_name: str,
    _current_user: User = Depends(require_roles(UserRole.ADMIN, UserRole.OWNER)),
) -> dict:
    try:
        clean_name = validate_ollama_model_name(model_name)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    base_url = get_settings().ollama_base_url.rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.request("DELETE", f"{base_url}/api/delete", json={"name": clean_name})
            resp.raise_for_status()
        return {"deleted": True, "model": clean_name}
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to delete Ollama model '{clean_name}': {type(exc).__name__}",
        ) from exc


@router.get("/memory/{project_id}", response_model=dict)
def inspect_project_memory(
    project_id: str,
    memory_type: str | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    project = get_accessible_project(db, project_id, current_user)
    query = db.query(ProjectMemoryRecord).filter(ProjectMemoryRecord.project_id == project.id)
    if memory_type:
        query = query.filter(ProjectMemoryRecord.memory_type == memory_type)
    rows = query.order_by(ProjectMemoryRecord.updated_at.desc()).limit(100).all()
    db_entries = [
        {
            "id": r.id,
            "memory_type": r.memory_type,
            "title": r.title,
            "content": r.content,
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "updated_at": r.updated_at.isoformat() if r.updated_at else None,
            "persisted": True,
        }
        for r in rows
    ]
    memory = getattr(get_orchestrator(), "_memory", None)
    runtime_entries = memory.recent(project.id, limit=25) if memory is not None else []
    return {
        "project_id": project.id,
        "entries": db_entries + runtime_entries,
        "persisted_entries": db_entries,
        "runtime_entries": runtime_entries,
        "count": len(db_entries) + len(runtime_entries),
    }


@router.post("/memory/{project_id}", response_model=dict, status_code=201)
def create_project_memory(
    project_id: str,
    payload: MemoryCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    project = get_accessible_project(db, project_id, current_user, require_write=True)
    row = ProjectMemoryRecord(
        project_id=project.id,
        user_id=current_user.id,
        memory_type=payload.memory_type,
        title=payload.title.strip(),
        content=payload.content.strip(),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return {
        "id": row.id,
        "project_id": row.project_id,
        "memory_type": row.memory_type,
        "title": row.title,
        "content": row.content,
        "persisted": True,
    }


@router.patch("/memory/{project_id}/{memory_id}", response_model=dict)
def update_project_memory(
    project_id: str,
    memory_id: str,
    payload: MemoryUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    project = get_accessible_project(db, project_id, current_user, require_write=True)
    row = (
        db.query(ProjectMemoryRecord)
        .filter(ProjectMemoryRecord.id == memory_id, ProjectMemoryRecord.project_id == project.id)
        .first()
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Memory entry not found.")
    if payload.title is not None:
        row.title = payload.title.strip()
    if payload.content is not None:
        row.content = payload.content.strip()
    if payload.memory_type is not None:
        row.memory_type = payload.memory_type
    db.commit()
    db.refresh(row)
    return {
        "id": row.id,
        "project_id": row.project_id,
        "memory_type": row.memory_type,
        "title": row.title,
        "content": row.content,
        "persisted": True,
    }


@router.delete("/memory/{project_id}/{memory_id}", response_model=dict)
def delete_project_memory_item(
    project_id: str,
    memory_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    project = get_accessible_project(db, project_id, current_user, require_write=True)
    row = (
        db.query(ProjectMemoryRecord)
        .filter(ProjectMemoryRecord.id == memory_id, ProjectMemoryRecord.project_id == project.id)
        .first()
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Memory entry not found.")
    db.delete(row)
    db.commit()
    return {"project_id": project.id, "memory_id": memory_id, "deleted": True}


@router.delete("/memory/{project_id}", response_model=dict)
def clear_project_memory(
    project_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    project = get_accessible_project(db, project_id, current_user, require_write=True)
    deleted_db = (
        db.query(ProjectMemoryRecord)
        .filter(ProjectMemoryRecord.project_id == project.id)
        .delete()
    )
    db.commit()
    memory = getattr(get_orchestrator(), "_memory", None)
    if memory is not None:
        memory.clear(project.id)
    return {"project_id": project.id, "cleared": True, "deleted_db_count": deleted_db}
