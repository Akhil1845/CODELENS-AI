"""Code analysis and sandboxed execution endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.app.database.session import get_db
from backend.app.dependencies.auth import get_accessible_project, get_current_user
from backend.app.models.entities import User
from backend.app.schemas.api import (
    CodeExecuteRequest,
    DetailedCodeAnalysisReport,
    DetailedExecutionResult,
    ProjectScopedRequest,
)
from backend.app.services.orchestration_bridge import (
    BackendModuleCoordinator,
    resolve_project_workspace,
)
from code_engine.service import get_code_engine
from shared.schemas import ExecutionRequest

router = APIRouter(prefix="/code", tags=["Code Engine"])


@router.post("/analyze", response_model=DetailedCodeAnalysisReport)
def analyze_code(
    payload: ProjectScopedRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DetailedCodeAnalysisReport:
    project = get_accessible_project(
        db, payload.project_id, current_user, require_write=True
    )
    workspace = resolve_project_workspace(project)
    detailed = get_code_engine().analyze_project_detailed(project.id, workspace)
    base = detailed["report"]
    response = DetailedCodeAnalysisReport(
        **base.model_dump(exclude={"languages"}),
        languages=detailed["languages"],
        imports=detailed["imports"],
        call_graph=detailed["call_graph"],
        circular_dependencies=detailed["circular_dependencies"],
        dead_code=detailed["dead_code"],
        maintainability_score=detailed["maintainability_score"],
        file_metrics=detailed["file_metrics"],
    )
    BackendModuleCoordinator().persist_code_analysis_report(
        db, project, base, response.model_dump(mode="json")
    )
    return response


@router.post("/execute", response_model=DetailedExecutionResult)
def execute_code_sandboxed(
    payload: CodeExecuteRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DetailedExecutionResult:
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
    out = get_code_engine().execute_sandboxed_with_trace(
        req,
        project_path=workspace,
        capture_trace=payload.capture_trace,
        max_steps=payload.max_trace_steps,
    )
    res = out["result"]
    return DetailedExecutionResult(
        **res.model_dump(),
        trace_steps=out["trace_steps"],
        trace_status=out["trace_status"],
        trace_backend=out["trace_backend"],
    )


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
