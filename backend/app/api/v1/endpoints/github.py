"""GitHub, CI/CD workflow inspection, and log intelligence endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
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


@router.get("/status", response_model=dict)
def get_github_connection_status(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Check whether a GitHub token is configured in Vault or environment without exposing plaintext."""
    from backend.app.core.config import get_settings
    from backend.app.vault.service import VaultService

    vault_creds = VaultService().list_credentials(
        db, user=current_user, credential_type="github_token", status="active"
    )
    if vault_creds:
        return {
            "configured": True,
            "source": "credential_vault",
            "masked_token": vault_creds[0].masked_value,
            "protected_branches": ["main"],
        }
    env_token = get_settings().github_token.strip()
    return {
        "configured": bool(env_token),
        "source": "environment" if env_token else "none",
        "masked_token": f"{env_token[:4]}****{env_token[-4:]}" if len(env_token) >= 8 else None,
        "protected_branches": ["main"],
    }


class GitHubRepoRequest(BaseModel):
    project_id: str
    owner: str = Field(min_length=1, max_length=100)
    repo: str = Field(min_length=1, max_length=100)


class GitHubRunsRequest(GitHubRepoRequest):
    workflow_id: int | str | None = None
    branch: str | None = Field(default=None, max_length=120)
    status: str | None = Field(default=None, max_length=40)
    page: int = Field(default=1, ge=1, le=100)
    per_page: int = Field(default=20, ge=1, le=50)


class GitHubJobLogsRequest(GitHubRepoRequest):
    workflow_name: str | None = Field(default=None, max_length=200)
    job_name: str | None = Field(default=None, max_length=200)
    analyze: bool = True


class LogAnalysisRequest(BaseModel):
    project_id: str
    log_text: str = Field(min_length=1, max_length=250_000)
    workflow_name: str | None = Field(default=None, max_length=200)
    job_name: str | None = Field(default=None, max_length=200)
    step_name: str | None = Field(default=None, max_length=200)


@router.post("/inspect", response_model=dict)
def inspect_project_git(
    payload: GitHubInspectRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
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


@router.post("/workflows/inspect", response_model=dict)
def inspect_local_workflows(
    payload: GitHubInspectRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    project = get_accessible_project(db, payload.project_id, current_user)
    workspace = resolve_project_workspace(project)
    return get_devops_service().inspect_workflows(project.id, workspace)


@router.post("/actions/workflows", response_model=dict)
async def list_github_workflows(
    payload: GitHubRepoRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    project = get_accessible_project(db, payload.project_id, current_user)
    result = await get_devops_service().github.list_workflows(payload.owner, payload.repo)
    return {"project_id": project.id, **result}


@router.post("/actions/runs", response_model=dict)
async def list_github_workflow_runs(
    payload: GitHubRunsRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    project = get_accessible_project(db, payload.project_id, current_user)
    result = await get_devops_service().github.list_workflow_runs(
        payload.owner,
        payload.repo,
        workflow_id=payload.workflow_id,
        branch=payload.branch,
        status=payload.status,
        page=payload.page,
        per_page=payload.per_page,
    )
    return {"project_id": project.id, **result}


@router.post("/actions/runs/{run_id}/jobs", response_model=dict)
async def list_github_run_jobs(
    run_id: int,
    payload: GitHubRepoRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if run_id <= 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="run_id must be positive.")
    project = get_accessible_project(db, payload.project_id, current_user)
    result = await get_devops_service().github.list_run_jobs(payload.owner, payload.repo, run_id)
    return {"project_id": project.id, "run_id": run_id, **result}


@router.post("/actions/jobs/{job_id}/logs", response_model=dict)
async def fetch_github_job_logs(
    job_id: int,
    payload: GitHubJobLogsRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if job_id <= 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="job_id must be positive.")
    project = get_accessible_project(db, payload.project_id, current_user)
    result = await get_devops_service().github.fetch_job_logs(
        payload.owner,
        payload.repo,
        job_id,
        workflow_name=payload.workflow_name,
        job_name=payload.job_name,
        analyze=payload.analyze,
    )
    return {"project_id": project.id, **result}


@router.post("/logs/analyze", response_model=dict)
def analyze_ci_build_logs(
    payload: LogAnalysisRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    project = get_accessible_project(db, payload.project_id, current_user)
    analysis = get_devops_service().analyze_build_logs(
        payload.log_text,
        workflow_name=payload.workflow_name,
        job_name=payload.job_name,
        step_name=payload.step_name,
    )
    return {"project_id": project.id, **analysis}
