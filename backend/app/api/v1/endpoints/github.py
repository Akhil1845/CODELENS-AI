"""GitHub and repository inspection endpoints (no destructive actions without approval)."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.app.database.session import get_db
from backend.app.dependencies.services import get_project_service
from backend.app.projects.service import ProjectService
from backend.app.schemas.api import (
    DevOpsActionProposal,
    GitHubInspectRequest,
    GitHubPreparePRRequest,
)
from backend.app.services.orchestration_bridge import resolve_project_workspace
from devops.service import get_devops_service

router = APIRouter(prefix="/github", tags=["GitHub & DevOps"])


@router.post("/inspect", response_model=dict)
def inspect_project_git(
    payload: GitHubInspectRequest,
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
) -> dict:
    project = project_service.get_project(db, payload.project_id)
    workspace = resolve_project_workspace(project)
    return get_devops_service().inspect_repository(project.id, workspace)


@router.post("/prepare-pr", response_model=DevOpsActionProposal)
def prepare_pull_request(
    payload: GitHubPreparePRRequest,
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
) -> DevOpsActionProposal:
    project = project_service.get_project(db, payload.project_id)
    return get_devops_service().prepare_pull_request_proposal(
        project.id,
        branch_name=payload.branch_name,
        title=payload.title,
        body=payload.body,
    )
