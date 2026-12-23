"""Multi-agent orchestration and model router inspection endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from agent_engine.model_router.router import get_model_router
from agent_engine.orchestrator.graph import get_orchestrator
from agent_engine.registry.registry import get_agent_registry
from backend.app.database.session import get_db
from backend.app.dependencies.services import get_project_service
from backend.app.projects.service import ProjectService
from backend.app.schemas.api import AgentRunRequest, AgentRunResponse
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


@router.post("/run", response_model=AgentRunResponse)
async def run_agent_workflow(
    payload: AgentRunRequest,
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
) -> AgentRunResponse:
    project = project_service.get_project(db, payload.project_id)
    workspace = resolve_project_workspace(project)
    orchestrator = get_orchestrator()
    result = await orchestrator.execute(
        project_id=project.id,
        project_path=str(workspace),
        instruction=payload.instruction,
        requested_agents=payload.agents,
        parameters=payload.parameters,
    )
    execution = _coordinator.persist_agent_execution(
        db,
        project_id=project.id,
        workflow_name="langgraph_central_orchestrator",
        instruction=payload.instruction,
        result_payload=result,
    )
    return AgentRunResponse(
        execution_id=execution.id,
        project_id=project.id,
        status=AgentStatus(result["status"]),
        execution_plan=result.get("execution_plan", []),
        agent_outputs=result.get("agent_outputs", {}),
        summary=result.get("summary", ""),
        errors=result.get("errors", []),
    )
