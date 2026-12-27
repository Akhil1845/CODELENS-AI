"""Deployment preparation and target health check endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.app.database.session import get_db
from backend.app.dependencies.auth import get_accessible_project, get_current_user
from backend.app.models.entities import User
from backend.app.schemas.api import (
    DeploymentHealthRequest,
    DeploymentPrepareRequest,
    DevOpsActionProposal,
)
from backend.app.services.orchestration_bridge import BackendModuleCoordinator
from devops.service import get_devops_service

router = APIRouter(prefix="/deployment", tags=["Deployment & Monitoring"])
_coordinator = BackendModuleCoordinator()


@router.post("/prepare", response_model=DevOpsActionProposal)
def prepare_deployment(
    payload: DeploymentPrepareRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> DevOpsActionProposal:
    project = get_accessible_project(
        db, payload.project_id, current_user, require_write=True
    )
    proposal = get_devops_service().prepare_deployment_plan(
        project.id,
        payload.provider,
        environment=payload.environment,
    )
    _coordinator.persist_deployment_proposal(
        db,
        project_id=project.id,
        provider=payload.provider,
        environment=payload.environment,
        details=proposal.details,
        actor_id=current_user.email,
    )
    return proposal


@router.post("/health", response_model=dict)
async def check_target_health(
    payload: DeploymentHealthRequest,
    _current_user: User = Depends(get_current_user),
) -> dict:
    return await get_devops_service().check_endpoint_health(payload.url)
