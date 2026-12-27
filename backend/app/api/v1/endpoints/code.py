"""Code analysis and sandboxed execution endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.app.database.session import get_db
from backend.app.dependencies.auth import get_accessible_project, get_current_user
from backend.app.models.entities import User
from backend.app.schemas.api import (
    CodeAnalysisReport,
    CodeExecuteRequest,
    ExecutionResult,
    ProjectScopedRequest,
)
from backend.app.services.orchestration_bridge import resolve_project_workspace
from code_engine.service import get_code_engine
from shared.schemas import ExecutionRequest

router = APIRouter(prefix="/code", tags=["Code Engine"])


@router.post("/analyze", response_model=CodeAnalysisReport)
def analyze_code(
    payload: ProjectScopedRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CodeAnalysisReport:
    project = get_accessible_project(
        db, payload.project_id, current_user, require_write=True
    )
    workspace = resolve_project_workspace(project)
    return get_code_engine().analyze_project(project.id, workspace)


@router.post("/execute", response_model=ExecutionResult)
def execute_code_sandboxed(
    payload: CodeExecuteRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ExecutionResult:
    project = get_accessible_project(
        db, payload.project_id, current_user, require_write=True
    )
    workspace = resolve_project_workspace(project)
    req = ExecutionRequest(
        project_id=project.id,
        language=payload.language,
        entrypoint=payload.entrypoint,
        code=payload.code,
        timeout_seconds=payload.timeout_seconds,
        network_disabled=True,
    )
    return get_code_engine().execute_sandboxed(req, project_path=workspace)


@router.post("/trace", response_model=dict)
def trace_code_sandboxed(
    payload: CodeExecuteRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    project = get_accessible_project(
        db, payload.project_id, current_user, require_write=True
    )
    workspace = resolve_project_workspace(project)
    req = ExecutionRequest(
        project_id=project.id,
        language=payload.language,
        entrypoint=payload.entrypoint,
        code=payload.code,
        timeout_seconds=payload.timeout_seconds,
        network_disabled=True,
    )
    return get_code_engine().trace_sandboxed(req, project_path=workspace)
