"""Multi-agent orchestration and model router inspection endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from agent_engine.model_router.router import get_model_router
from agent_engine.orchestrator.graph import get_orchestrator
from agent_engine.registry.registry import get_agent_registry
from backend.app.database.session import get_db
from backend.app.dependencies.services import get_project_service
from backend.app.projects.service import ProjectService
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


@router.post("/run", response_model=AgentRunResponse)
async def run_agent_workflow(
    payload: AgentRunRequest,
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
) -> AgentRunResponse:
    project = project_service.get_project(db, payload.project_id)
    workspace = resolve_project_workspace(project)
    parameters = dict(payload.parameters)
    if payload.auto_route:
        parameters["auto_route"] = True
    result = await get_orchestrator().execute(
        project_id=project.id,
        project_path=str(workspace),
        instruction=payload.instruction,
        requested_agents=payload.agents,
        workflow_name=payload.workflow_name,
        parameters=parameters,
        provider=payload.provider,
        model=payload.model,
        max_retries=payload.max_retries,
        default_timeout_seconds=payload.timeout_seconds,
    )
    return _to_response(db, project_id=project.id, instruction=payload.instruction, result=result)


@router.post("/approvals/{thread_id}", response_model=AgentRunResponse)
async def resolve_agent_approval(
    thread_id: str,
    payload: AgentApprovalRequest,
    db: Session = Depends(get_db),
) -> AgentRunResponse:
    """Approve or reject a workflow paused at the approval gate, then resume it."""
    try:
        result = await get_orchestrator().resume_approval(
            thread_id=thread_id,
            approved=payload.approved,
            actor=payload.actor,
            reason=payload.reason,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return _to_response(
        db,
        project_id=str(result["project_id"]),
        instruction=str(result.get("instruction", "")),
        result=result,
    )
