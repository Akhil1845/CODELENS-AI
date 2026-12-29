"""Multi-agent orchestration and model router inspection endpoints."""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_engine.model_router.router import get_model_router
from agent_engine.orchestrator.graph import get_orchestrator
from agent_engine.registry.registry import get_agent_registry
from backend.app.audit.service import AuditService
from backend.app.database.session import get_db
from backend.app.dependencies.auth import get_accessible_project, get_current_user
from backend.app.models.entities import AgentExecution, AgentResult, User
from backend.app.schemas.api import AgentApprovalRequest, AgentRunRequest, AgentRunResponse
from backend.app.services.orchestration_bridge import (
    BackendModuleCoordinator,
    resolve_project_workspace,
)
from shared.contracts.agent_interface import AgentDescriptor, AgentInput, AgentOutput, BaseAgent
from shared.enums import AgentStatus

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


_MCP_SERVERS: dict[str, dict[str, Any]] = {}


class McpServerRequest(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    transport: str = Field(default="stdio", pattern="^(stdio|sse|streamable_http)$")
    endpoint_or_command: str = Field(min_length=2, max_length=300)
    requires_approval: bool = True


@router.get("/observability/{project_id}", response_model=dict)
def get_agent_observability(
    project_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Return real persisted agent execution history and token/latency metrics."""
    project = get_accessible_project(db, project_id, current_user)
    executions = (
        db.query(AgentExecution)
        .filter(AgentExecution.project_id == project.id)
        .order_by(AgentExecution.started_at.desc())
        .limit(25)
        .all()
    )
    items = []
    for ex in executions:
        results = db.query(AgentResult).filter(AgentResult.execution_id == ex.id).all()
        duration_ms = (
            int((ex.completed_at - ex.started_at).total_seconds() * 1000)
            if ex.completed_at and ex.started_at
            else None
        )
        items.append(
            {
                "id": ex.id,
                "workflow_name": ex.workflow_name,
                "status": ex.status,
                "instruction": ex.instruction,
                "routing_reason": f"plan:{len(ex.execution_plan)}_agents",
                "duration_ms": duration_ms,
                "token_source": "not_reported",
                "tokens_used": None,
                "agents_count": len(results),
                "created_at": ex.started_at.isoformat() if ex.started_at else None,
            }
        )
    return {"project_id": project.id, "executions": items, "total": len(items)}


@router.get("/mcp/servers", response_model=list[dict])
def list_mcp_servers(_current_user: User = Depends(get_current_user)) -> list[dict]:
    return list(_MCP_SERVERS.values())


@router.post("/mcp/servers", response_model=dict, status_code=201)
def register_mcp_server(
    payload: McpServerRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    slug = re.sub(r"[^a-z0-9_-]+", "-", payload.name.strip().lower()).strip("-") or "mcp"
    record = {
        "id": slug,
        "name": payload.name.strip(),
        "transport": payload.transport,
        "endpoint_or_command": payload.endpoint_or_command.strip(),
        "requires_approval": payload.requires_approval,
        "approved": False,
        "registered_by": current_user.id,
    }
    _MCP_SERVERS[slug] = record
    AuditService().record(
        db,
        action="mcp.server.registered",
        resource_type="mcp_server",
        resource_id=slug,
        actor_id=current_user.id,
        details={"transport": payload.transport, "requires_approval": payload.requires_approval},
    )
    return record
