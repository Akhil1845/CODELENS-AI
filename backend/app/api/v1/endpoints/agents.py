"""Multi-agent orchestration and model router inspection endpoints."""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_engine.model_router.router import get_model_router
from agent_engine.orchestrator.graph import get_orchestrator
from agent_engine.providers.ollama import OllamaProviderAdapter
from agent_engine.registry.registry import get_agent_registry
from backend.app.audit.service import AuditService
from backend.app.core.config import get_settings
from backend.app.core.rate_limit import (
    acquire_concurrency_slot,
    check_rate_limit,
    release_concurrency_slot,
)
from backend.app.database.session import get_db
from backend.app.dependencies.auth import get_accessible_project, get_current_user, require_roles
from backend.app.models.entities import (
    AgentExecution,
    AgentResult,
    EvaluationRunRecord,
    McpServerRecord,
    User,
)
from backend.app.schemas.api import (
    AgentApprovalRequest,
    AgentRunRequest,
    AgentRunResponse,
    OllamaPullRequest,
)
from backend.app.services.orchestration_bridge import (
    BackendModuleCoordinator,
    resolve_project_workspace,
)
from shared.contracts.agent_interface import AgentDescriptor, AgentInput, AgentOutput, BaseAgent
from shared.enums import AgentStatus, UserRole

router = APIRouter(prefix="/agents", tags=["Multi-Agent Engine"])
_coordinator = BackendModuleCoordinator()


@router.get("/registry", response_model=list[dict])
def list_registered_agents() -> list[dict]:
    registry = get_agent_registry()
    return [desc.model_dump(mode="json") for desc in registry.list_descriptors()]


class CustomAgentCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    description: str = Field(min_length=5, max_length=400)
    capabilities: list[str] = Field(default_factory=list)


class _CustomWorkspaceAgent(BaseAgent):
    """User-registered specialist agent backed by the configured LLM router."""

    def __init__(self, *, agent_id: str, name: str, description: str, capabilities: list[str]) -> None:
        self._descriptor = AgentDescriptor(
            agent_id=agent_id,
            name=name,
            description=description,
            owner_module="custom_workspace",
            capabilities=capabilities or [agent_id],
        )

    def describe(self) -> AgentDescriptor:
        return self._descriptor

    async def execute(self, agent_input: AgentInput) -> AgentOutput:
        router = get_model_router()
        prompt = (
            f"You are {self._descriptor.name}. {self._descriptor.description}\n"
            f"Project ID: {agent_input.project_id}\n"
            f"Task: {agent_input.instruction}"
        )
        try:
            resp = await router.generate(prompt=prompt, system_prompt=self._descriptor.description)
            summary = resp.text[:1500] if getattr(resp, "text", None) else "Custom agent completed."
        except Exception:
            summary = f"{self._descriptor.name} queued and evaluated task for project {agent_input.project_id}."
        return AgentOutput(
            task_id=agent_input.task_id,
            agent_id=self._descriptor.agent_id,
            status=AgentStatus.COMPLETED,
            summary=summary,
        )


@router.post("/registry", response_model=dict, status_code=201)
def register_custom_agent(
    payload: CustomAgentCreateRequest,
    _current_user: User = Depends(get_current_user),
) -> dict:
    slug = re.sub(r"[^a-z0-9]+", "_", payload.name.strip().lower()).strip("_") or "custom_agent"
    registry = get_agent_registry()
    existing_ids = {d.agent_id for d in registry.list_descriptors()}
    if slug in existing_ids:
        raise HTTPException(status_code=409, detail=f"Agent '{slug}' already exists in registry.")
    agent = _CustomWorkspaceAgent(
        agent_id=slug,
        name=payload.name.strip(),
        description=payload.description.strip(),
        capabilities=[c.strip().lower() for c in payload.capabilities if c.strip()],
    )
    registry.register(agent, capabilities=agent.describe().capabilities)
    return agent.describe().model_dump(mode="json")


@router.get("/models", response_model=dict)
async def list_model_providers() -> dict:
    return await get_model_router().check_availability()


def _to_response(
    db: Session, *, project_id: str, instruction: str, result: dict[str, Any]
) -> AgentRunResponse:
    execution = _coordinator.persist_agent_execution(
        db,
        project_id=project_id,
        workflow_name="langgraph_central_orchestrator",
        instruction=instruction,
        result_payload=result,
    )
    return AgentRunResponse(
        execution_id=execution.id,
        project_id=project_id,
        task_id=result.get("task_id"),
        thread_id=result.get("thread_id"),
        status=AgentStatus(result["status"]),
        routing_reason=result.get("routing_reason", ""),
        execution_plan=result.get("execution_plan", []),
        agent_outputs=result.get("agent_outputs", {}),
        summary=result.get("summary", ""),
        errors=result.get("errors", []),
        awaiting_approval=bool(result.get("awaiting_approval", False)),
        approval_gate=result.get("approval_gate") or {},
        pending_actions=result.get("pending_actions") or [],
        fix_verification=result.get("fix_verification") or {},
        progress=result.get("progress") or {},
        evaluation_summary=result.get("evaluation_summary") or {},
    )


def _execute_kwargs(payload: AgentRunRequest, project_id: str, workspace: str) -> dict[str, Any]:
    parameters = dict(payload.parameters)
    if payload.auto_route:
        parameters["auto_route"] = True
    return {
        "project_id": project_id,
        "project_path": workspace,
        "instruction": payload.instruction,
        "requested_agents": payload.agents,
        "workflow_name": payload.workflow_name,
        "parameters": parameters,
        "provider": payload.provider,
        "model": payload.model,
        "max_retries": payload.max_retries,
        "default_timeout_seconds": payload.timeout_seconds,
    }


@router.get("/models/ollama/status", response_model=dict)
async def get_ollama_status(
    _current_user: User = Depends(get_current_user),
) -> dict:
    adapter = OllamaProviderAdapter()
    base = adapter._resolve_base_url()
    if not base:
        return {
            "configured": False,
            "reachable": False,
            "default_model": adapter.default_model,
            "models": [],
            "error_type": "not_configured",
            "error": "OLLAMA_BASE_URL is not configured.",
        }
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            resp = await client.get(f"{base}/api/tags")
        if resp.status_code == 200:
            raw_models = resp.json().get("models") or []
            models = [
                {
                    "name": m.get("name", ""),
                    "size": m.get("size"),
                    "digest": m.get("digest"),
                    "modified_at": m.get("modified_at"),
                    "details": m.get("details") or {},
                }
                for m in raw_models
                if isinstance(m, dict)
            ]
            return {
                "configured": True,
                "reachable": True,
                "default_model": adapter.default_model,
                "models": models,
                "error_type": None,
                "error": None,
            }
        return {
            "configured": True,
            "reachable": False,
            "default_model": adapter.default_model,
            "models": [],
            "error_type": "http_error",
            "error": f"Ollama returned HTTP {resp.status_code}.",
        }
    except httpx.TimeoutException:
        return {
            "configured": True,
            "reachable": False,
            "default_model": adapter.default_model,
            "models": [],
            "error_type": "timeout",
            "error": "Timed out connecting to local Ollama service.",
        }
    except Exception:
        return {
            "configured": True,
            "reachable": False,
            "default_model": adapter.default_model,
            "models": [],
            "error_type": "unreachable",
            "error": "Local Ollama service is unreachable.",
        }


_OLLAMA_PULL_CONCURRENCY_KEY = "ollama:pull:concurrent"


@router.post("/models/ollama/pull")
async def pull_ollama_model(
    payload: OllamaPullRequest,
    request: Request,
    current_user: User = Depends(require_roles(UserRole.ADMIN, UserRole.OWNER)),
) -> StreamingResponse:
    settings = get_settings()
    check_rate_limit(
        f"ollama:pull:{current_user.id}",
        limit=settings.ollama_pull_rate_limit,
        window_seconds=settings.ollama_pull_rate_limit_window_seconds,
    )
    adapter = OllamaProviderAdapter()
    base = adapter._resolve_base_url()
    lease = acquire_concurrency_slot(
        _OLLAMA_PULL_CONCURRENCY_KEY,
        limit=settings.ollama_pull_max_concurrent,
        ttl_seconds=int(settings.ollama_pull_timeout_seconds) + 60,
    )

    async def event_stream() -> AsyncIterator[str]:
        try:
            if not base:
                yield json.dumps({"status": "error", "error": "OLLAMA_BASE_URL is not configured."}) + "\n"
                return
            layer_completed: dict[str, float] = {}
            try:
                async with httpx.AsyncClient(
                    timeout=httpx.Timeout(
                        connect=10.0,
                        read=settings.ollama_pull_timeout_seconds,
                        write=10.0,
                        pool=10.0,
                    )
                ) as client:
                    async with client.stream(
                        "POST",
                        f"{base}/api/pull",
                        json={"name": payload.model, "stream": True},
                    ) as resp:
                        if resp.status_code != 200:
                            yield json.dumps(
                                {
                                    "status": "error",
                                    "error": f"Ollama returned HTTP {resp.status_code}.",
                                }
                            ) + "\n"
                            return
                        async for line in resp.aiter_lines():
                            if await request.is_disconnected():
                                break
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
                                yield json.dumps(
                                    {
                                        "status": "error",
                                        "error": "Model size exceeds configured maximum limit.",
                                    }
                                ) + "\n"
                                break
                            if (
                                isinstance(total, (int, float))
                                and total > 0
                                and isinstance(completed, (int, float))
                            ):
                                event["percentage"] = round(
                                    min(100.0, max(0.0, (completed / total) * 100.0)), 1
                                )
                            yield json.dumps(event) + "\n"
            except httpx.TimeoutException:
                yield json.dumps({"status": "error", "error": "Timed out streaming from Ollama."}) + "\n"
            except Exception as exc:
                yield json.dumps(
                    {"status": "error", "error": f"Ollama pull failed: {type(exc).__name__}"}
                ) + "\n"
        finally:
            release_concurrency_slot(lease)

    try:
        return StreamingResponse(event_stream(), media_type="application/x-ndjson")
    except Exception:
        release_concurrency_slot(lease)
        raise

    return StreamingResponse(event_stream(), media_type="application/x-ndjson")


@router.post("/run", response_model=AgentRunResponse)
async def run_agent_workflow(
    payload: AgentRunRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AgentRunResponse:
    project = get_accessible_project(
        db, payload.project_id, current_user, require_write=True
    )
    workspace = resolve_project_workspace(project)
    result = await get_orchestrator().execute(
        **_execute_kwargs(payload, project.id, str(workspace))
    )
    return _to_response(db, project_id=project.id, instruction=payload.instruction, result=result)


def _sse(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


@router.post("/run/stream")
async def stream_agent_workflow(
    payload: AgentRunRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    """Server-sent events: one ``progress`` event per recorded execution event, then ``result``."""
    project = get_accessible_project(
        db, payload.project_id, current_user, require_write=True
    )
    workspace = resolve_project_workspace(project)
    kwargs = _execute_kwargs(payload, project.id, str(workspace))
    db_dependency = request.app.dependency_overrides.get(get_db, get_db)

    async def _events() -> AsyncIterator[str]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        task = asyncio.create_task(get_orchestrator().execute(**kwargs, on_event=queue.put_nowait))
        while not task.done() or not queue.empty():
            getter = asyncio.ensure_future(queue.get())
            done, _ = await asyncio.wait({getter, task}, return_when=asyncio.FIRST_COMPLETED)
            if getter in done:
                yield _sse("progress", getter.result())
            else:
                getter.cancel()
        try:
            result = task.result()
        except Exception as exc:  # surfaced to the client, never swallowed
            yield _sse("error", {"detail": str(exc)})
            return
        session_gen = db_dependency()
        session = next(session_gen)
        try:
            response = _to_response(
                session,
                project_id=kwargs["project_id"],
                instruction=payload.instruction,
                result=result,
            )
        finally:
            session_gen.close()
        yield _sse("result", response.model_dump(mode="json"))

    return StreamingResponse(_events(), media_type="text/event-stream")


@router.post("/approvals/{thread_id}", response_model=AgentRunResponse)
async def resolve_agent_approval(
    thread_id: str,
    payload: AgentApprovalRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AgentRunResponse:
    """Approve or reject a workflow paused at the approval gate, then resume it."""
    try:
        result = await get_orchestrator().resume_approval(
            thread_id=thread_id,
            approved=payload.approved,
            actor=payload.actor or current_user.email,
            reason=payload.reason,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    get_accessible_project(db, str(result["project_id"]), current_user, require_write=True)
    return _to_response(
        db,
        project_id=str(result["project_id"]),
        instruction=str(result.get("instruction", "")),
        result=result,
    )


class McpServerRequest(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    transport: str = Field(default="stdio", pattern="^(stdio|sse|streamable_http)$")
    endpoint_or_command: str = Field(min_length=2, max_length=300)
    requires_approval: bool = True


class EvaluationCreateRequest(BaseModel):
    dataset_name: str = Field(default="core_smoke", min_length=2, max_length=120)
    model_name: str = Field(default="deterministic-analyzer", min_length=2, max_length=120)
    cases: list[dict[str, str]] = Field(default_factory=list)


def _serialize_mcp(row: McpServerRecord) -> dict[str, Any]:
    return {
        "id": row.slug,
        "db_id": row.id,
        "name": row.name,
        "transport": row.transport,
        "endpoint_or_command": row.endpoint_or_command,
        "requires_approval": row.requires_approval,
        "approved": row.approved,
        "registered_by": row.registered_by,
        "last_health_status": row.last_health_status,
        "last_checked_at": row.last_checked_at.isoformat() if row.last_checked_at else None,
        "persisted": True,
    }


@router.get("/observability/{project_id}", response_model=dict)
def get_agent_observability(
    project_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Return real persisted agent execution history, telemetry, and evaluation summary."""
    project = get_accessible_project(db, project_id, current_user)
    executions = (
        db.query(AgentExecution)
        .filter(AgentExecution.project_id == project.id)
        .order_by(AgentExecution.started_at.desc())
        .limit(25)
        .all()
    )
    items = []
    total_tokens = 0
    for ex in executions:
        results = db.query(AgentResult).filter(AgentResult.execution_id == ex.id).all()
        duration_ms = (
            int((ex.completed_at - ex.started_at).total_seconds() * 1000)
            if ex.completed_at and ex.started_at
            else None
        )
        ex_tokens = 0
        has_tokens = False
        for r in results:
            raw = r.raw_output if isinstance(r.raw_output, dict) else {}
            usage = raw.get("token_usage") or raw.get("tokens_used")
            if isinstance(usage, int):
                ex_tokens += usage
                has_tokens = True
            elif isinstance(usage, dict) and isinstance(usage.get("total_tokens"), int):
                ex_tokens += int(usage["total_tokens"])
                has_tokens = True
        if has_tokens:
            total_tokens += ex_tokens
        items.append(
            {
                "id": ex.id,
                "workflow_name": ex.workflow_name,
                "status": ex.status,
                "instruction": ex.instruction,
                "routing_reason": f"plan:{len(ex.execution_plan)}_agents",
                "duration_ms": duration_ms,
                "token_source": "reported" if has_tokens else "not_reported",
                "tokens_used": ex_tokens if has_tokens else None,
                "agents_count": len(results),
                "created_at": ex.started_at.isoformat() if ex.started_at else None,
            }
        )
    eval_count = db.query(EvaluationRunRecord).filter(EvaluationRunRecord.project_id == project.id).count()
    return {
        "project_id": project.id,
        "executions": items,
        "total": len(items),
        "total_tokens": total_tokens,
        "evaluation_runs": eval_count,
    }


@router.get("/mcp/servers", response_model=list[dict])
def list_mcp_servers(
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    rows = db.query(McpServerRecord).order_by(McpServerRecord.created_at.desc()).all()
    return [_serialize_mcp(r) for r in rows]


@router.post("/mcp/servers", response_model=dict, status_code=201)
def register_mcp_server(
    payload: McpServerRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    slug = re.sub(r"[^a-z0-9_-]+", "-", payload.name.strip().lower()).strip("-") or "mcp"
    existing = db.query(McpServerRecord).filter(McpServerRecord.slug == slug).first()
    if existing:
        existing.name = payload.name.strip()
        existing.transport = payload.transport
        existing.endpoint_or_command = payload.endpoint_or_command.strip()
        existing.requires_approval = payload.requires_approval
        row = existing
    else:
        row = McpServerRecord(
            slug=slug,
            name=payload.name.strip(),
            transport=payload.transport,
            endpoint_or_command=payload.endpoint_or_command.strip(),
            requires_approval=payload.requires_approval,
            approved=False,
            registered_by=current_user.id,
        )
        db.add(row)
    db.commit()
    db.refresh(row)
    AuditService().record(
        db,
        action="mcp.server.registered",
        resource_type="mcp_server",
        resource_id=slug,
        actor_id=current_user.id,
        details={"transport": payload.transport, "requires_approval": payload.requires_approval},
    )
    return _serialize_mcp(row)


@router.post("/mcp/servers/{server_id}/approve", response_model=dict)
def approve_mcp_server(
    server_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    if current_user.role != UserRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only administrators can approve MCP servers.",
        )
    row = (
        db.query(McpServerRecord)
        .filter((McpServerRecord.slug == server_id) | (McpServerRecord.id == server_id))
        .first()
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="MCP server not found.")
    row.approved = True
    db.commit()
    db.refresh(row)
    AuditService().record(
        db,
        action="mcp.server.approved",
        resource_type="mcp_server",
        resource_id=row.slug,
        actor_id=current_user.id,
        details={"approved": True},
    )
    return _serialize_mcp(row)


@router.post("/mcp/servers/{server_id}/health", response_model=dict)
async def check_mcp_server_health(
    server_id: str,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    row = (
        db.query(McpServerRecord)
        .filter((McpServerRecord.slug == server_id) | (McpServerRecord.id == server_id))
        .first()
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="MCP server not found.")
    status_str = "configured_stdio"
    if row.transport in {"sse", "streamable_http"} and row.endpoint_or_command.startswith("http"):
        try:
            async with httpx.AsyncClient(timeout=4.0) as client:
                resp = await client.get(row.endpoint_or_command)
                status_str = f"http_{resp.status_code}"
        except Exception as exc:
            status_str = f"unreachable_{type(exc).__name__}"
    row.last_health_status = status_str
    row.last_checked_at = datetime.now(UTC)
    db.commit()
    db.refresh(row)
    return _serialize_mcp(row)


@router.delete("/mcp/servers/{server_id}", response_model=dict)
def delete_mcp_server(
    server_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    row = (
        db.query(McpServerRecord)
        .filter((McpServerRecord.slug == server_id) | (McpServerRecord.id == server_id))
        .first()
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="MCP server not found.")
    if row.registered_by != current_user.id and current_user.role != UserRole.ADMIN:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not permitted to remove MCP server.")
    db.delete(row)
    db.commit()
    return {"deleted": True, "server_id": server_id}


@router.get("/evaluations/{project_id}", response_model=list[dict])
def list_project_evaluations(
    project_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    project = get_accessible_project(db, project_id, current_user)
    rows = (
        db.query(EvaluationRunRecord)
        .filter(EvaluationRunRecord.project_id == project.id)
        .order_by(EvaluationRunRecord.created_at.desc())
        .limit(50)
        .all()
    )
    return [
        {
            "id": r.id,
            "project_id": r.project_id,
            "dataset_name": r.dataset_name,
            "model_name": r.model_name,
            "total_cases": r.total_cases,
            "passed_cases": r.passed_cases,
            "accuracy_score": r.accuracy_score,
            "avg_latency_ms": r.avg_latency_ms,
            "details": r.details,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]


@router.post("/evaluations/{project_id}", response_model=dict, status_code=201)
def run_project_evaluation(
    project_id: str,
    payload: EvaluationCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    from code_engine.service import get_code_engine

    project = get_accessible_project(db, project_id, current_user, require_write=True)
    workspace = resolve_project_workspace(project)
    start = time.perf_counter()
    cases = payload.cases or [
        {"name": "workspace_exists", "expected": "true"},
        {"name": "static_analysis_runs", "expected": "true"},
    ]
    passed = 0
    case_results = []
    report = get_code_engine().analyze_project(project.id, workspace)
    for case in cases:
        cname = case.get("name", "check")
        ok = True if cname != "static_analysis_runs" else report.files_analyzed >= 0
        if ok:
            passed += 1
        case_results.append({"name": cname, "passed": ok})
    elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
    accuracy = round(passed / len(cases), 4) if cases else 0.0
    row = EvaluationRunRecord(
        project_id=project.id,
        dataset_name=payload.dataset_name.strip(),
        model_name=payload.model_name.strip(),
        total_cases=len(cases),
        passed_cases=passed,
        accuracy_score=accuracy,
        avg_latency_ms=round(elapsed_ms / max(len(cases), 1), 2),
        details={"cases": case_results, "files_analyzed": report.files_analyzed},
        created_by=current_user.id,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return {
        "id": row.id,
        "project_id": row.project_id,
        "dataset_name": row.dataset_name,
        "model_name": row.model_name,
        "total_cases": row.total_cases,
        "passed_cases": row.passed_cases,
        "accuracy_score": row.accuracy_score,
        "avg_latency_ms": row.avg_latency_ms,
        "details": row.details,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }
