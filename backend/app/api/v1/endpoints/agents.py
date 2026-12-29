"""Multi-agent orchestration and model router inspection endpoints."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from agent_engine.model_router.router import get_model_router
from agent_engine.orchestrator.graph import get_orchestrator
from agent_engine.registry.registry import get_agent_registry
from backend.app.database.session import get_db
from backend.app.dependencies.auth import get_accessible_project, get_current_user
from backend.app.models.entities import User
from backend.app.schemas.api import AgentApprovalRequest, AgentRunRequest, AgentRunResponse
from backend.app.services.orchestration_bridge import (
    BackendModuleCoordinator,
    resolve_project_workspace,
)
from shared.enums import AgentStatus

router = APIRouter(prefix="/agents", tags=["Multi-Agent Engine"])
_coordinator = BackendModuleCoordinator()


@router.get("/registry", response_model=list[dict])
def list_registered_agents() -> list[dict]:
    registry = get_agent_registry()
    return [desc.model_dump(mode="json") for desc in registry.list_descriptors()]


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
