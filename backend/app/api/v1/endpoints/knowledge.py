"""Shared RAG knowledge engine endpoints."""

from __future__ import annotations

import httpx
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from agent_engine.orchestrator.graph import get_orchestrator
from backend.app.core.config import get_settings
from backend.app.database.session import get_db
from backend.app.dependencies.auth import get_accessible_project, get_current_user
from backend.app.models.entities import User
from backend.app.schemas.api import (
    IndexingSummary,
    KnowledgeRetrieveRequest,
    ProjectScopedRequest,
    RetrievalResponse,
)
from backend.app.services.orchestration_bridge import (
    BackendModuleCoordinator,
    resolve_project_workspace,
)
from knowledge_engine.service import get_knowledge_service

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


@router.get("/memory/{project_id}", response_model=dict)
def inspect_project_memory(
    project_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    project = get_accessible_project(db, project_id, current_user)
    memory = getattr(get_orchestrator(), "_memory", None)
    entries = memory.recent(project.id, limit=25) if memory is not None else []
    return {"project_id": project.id, "entries": entries, "count": len(entries)}


@router.delete("/memory/{project_id}", response_model=dict)
def clear_project_memory(
    project_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    project = get_accessible_project(db, project_id, current_user, require_write=True)
    memory = getattr(get_orchestrator(), "_memory", None)
    if memory is not None:
        memory.clear(project.id)
    return {"project_id": project.id, "cleared": True}
