"""CRUD, registration, and execution endpoints for declarative custom agents (REQ-47)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from agent_engine.orchestrator.graph import get_orchestrator
from backend.app.api.v1.endpoints.agents import _to_response
from backend.app.database.session import get_db
from backend.app.dependencies.services import get_project_service
from backend.app.projects.service import ProjectService
from backend.app.schemas.api import (
    AgentRunResponse,
    CustomAgentResponse,
    CustomAgentRunRequest,
    CustomAgentUpsertRequest,
)
from backend.app.services.custom_agents import CustomAgentService
from backend.app.services.orchestration_bridge import resolve_project_workspace

router = APIRouter(prefix="/agents/custom", tags=["Custom Agents"])


def _service(db: Session) -> CustomAgentService:
    return CustomAgentService(db)


@router.get("", response_model=list[CustomAgentResponse])
def list_custom_agents(db: Session = Depends(get_db)) -> list[CustomAgentResponse]:
    service = _service(db)
    service.sync_runtime()
    return [
        CustomAgentResponse(**service.record_payload(record))
        for record in service.list_records()
    ]


@router.post("", response_model=CustomAgentResponse, status_code=201)
def create_custom_agent(
    payload: CustomAgentUpsertRequest,
    db: Session = Depends(get_db),
) -> CustomAgentResponse:
    record = _service(db).save_definition(payload.definition)
    return CustomAgentResponse(**_service(db).record_payload(record))


@router.get("/{agent_id}", response_model=CustomAgentResponse)
def get_custom_agent(agent_id: str, db: Session = Depends(get_db)) -> CustomAgentResponse:
    service = _service(db)
    record = service.get_record(agent_id)
    return CustomAgentResponse(**service.record_payload(record))


@router.put("/{agent_id}", response_model=CustomAgentResponse)
def update_custom_agent(
    agent_id: str,
    payload: CustomAgentUpsertRequest,
    db: Session = Depends(get_db),
) -> CustomAgentResponse:
    service = _service(db)
    service.get_record(agent_id)  # 404 when missing; agent_id path must match body
    if payload.definition.agent_id != agent_id:
        from shared.exceptions import ValidationError

        raise ValidationError(
            f"Path agent_id '{agent_id}' does not match definition agent_id "
            f"'{payload.definition.agent_id}'."
        )
    record = service.save_definition(payload.definition)
    return CustomAgentResponse(**service.record_payload(record))


@router.delete("/{agent_id}", status_code=204)
def delete_custom_agent(agent_id: str, db: Session = Depends(get_db)) -> Response:
    _service(db).delete_definition(agent_id)
    return Response(status_code=204)


@router.post("/{agent_id}/run", response_model=AgentRunResponse)
async def run_custom_agent(
    agent_id: str,
    payload: CustomAgentRunRequest,
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
) -> AgentRunResponse:
    """Execute a persisted custom agent as the sole requested agent in a workflow."""
    service = _service(db)
    service.get_record(agent_id)  # raises 404 via handler when missing
    service.sync_runtime()
    project = project_service.get_project(db, payload.project_id)
    workspace = resolve_project_workspace(project)
    parameters = dict(payload.parameters)
    result = await get_orchestrator().execute(
        project_id=project.id,
        project_path=str(workspace),
        instruction=payload.instruction,
        requested_agents=[agent_id],
        parameters=parameters,
        provider=payload.provider,
        model=payload.model,
        max_retries=payload.max_retries,
        default_timeout_seconds=payload.timeout_seconds,
    )
    return _to_response(db, project_id=project.id, instruction=payload.instruction, result=result)
