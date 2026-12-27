"""GitHub and repository inspection endpoints (no destructive actions without approval)."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.app.database.session import get_db
from backend.app.dependencies.auth import get_accessible_project, get_current_user
from backend.app.models.entities import User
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
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    project = get_accessible_project(db, payload.project_id, current_user)
    workspace = resolve_project_workspace(project)
    return get_devops_service().inspect_repository(project.id, workspace)


@router.post("/prepare-pr", response_model=DevOpsActionProposal)
def prepare_pull_request(
    payload: GitHubPreparePRRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DevOpsActionProposal:
    project = get_accessible_project(
        db, payload.project_id, current_user, require_write=True
    )
    return get_devops_service().prepare_pull_request_proposal(
        project.id,
        branch_name=payload.branch_name,
        title=payload.title,
        body=payload.body,
    )
