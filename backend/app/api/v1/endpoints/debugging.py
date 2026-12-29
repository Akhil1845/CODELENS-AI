"""Debugging, stack trace inspection, and bug reproduction endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from backend.app.database.session import get_db
from backend.app.dependencies.auth import get_accessible_project, get_current_user
from backend.app.models.entities import User
from backend.app.schemas.api import (
    BugPatchActionResponse,
    BugPatchApplyRequest,
    BugReproduceRequest,
    BugReproduceResponse,
    BugRollbackRequest,
    DebugTraceRequest,
    DebugTraceResponse,
)
from backend.app.services.orchestration_bridge import (
    BackendModuleCoordinator,
    resolve_project_workspace,
)
from code_engine.debugger.trace_parser import compare_expected_actual, parse_stack_trace
from code_engine.service import get_code_engine
from shared.enums import EvidenceStatus
from shared.exceptions import SecurityBoundaryError, ValidationError

router = APIRouter(prefix="/debugging", tags=["Debugging"])


@router.post("/analyze-trace", response_model=DebugTraceResponse)
def analyze_stack_trace(
    payload: DebugTraceRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DebugTraceResponse:
    project = get_accessible_project(db, payload.project_id, current_user)
    parsed = parse_stack_trace(payload.traceback_text)
    comparison = compare_expected_actual(payload.expected_output, payload.actual_output)
    status_val = (
        EvidenceStatus.SOURCE_CONFIRMED
        if parsed["frames"] or parsed["exception_type"]
        else EvidenceStatus.NOT_DETECTED
    )
    return DebugTraceResponse(
        project_id=project.id,
        language=parsed.get("language", "unknown"),
        exception_type=parsed["exception_type"],
        exception_message=parsed["exception_message"],
        frames=parsed["frames"],
        failing_frame=parsed.get("failing_frame"),
        output_comparison=comparison,
        status=status_val,
    )


@router.post("/reproduce", response_model=BugReproduceResponse)
def reproduce_bug(
    payload: BugReproduceRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BugReproduceResponse:
    project = get_accessible_project(
        db, payload.project_id, current_user, require_write=True
    )
    workspace = resolve_project_workspace(project)
    session = get_code_engine().reproduce_bug(
        project_id=project.id,
        project_path=workspace,
        traceback_text=payload.traceback_text,
        error_description=payload.error_description,
        target_file=payload.target_file,
        repro_code=payload.repro_code,
        language=payload.language,
        expected_output=payload.expected_output,
        actual_output=payload.actual_output,
        proposed_patched_code=payload.proposed_patched_code,
    )
    BackendModuleCoordinator().persist_bug_reproduction_proposal(
        db, project_id=project.id, session_data=session, actor_id=current_user.id
    )
    return BugReproduceResponse(**session)


@router.post("/apply-patch", response_model=BugPatchActionResponse)
def apply_bug_patch(
    payload: BugPatchApplyRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BugPatchActionResponse:
    project = get_accessible_project(
        db, payload.project_id, current_user, require_write=True
    )
    workspace = resolve_project_workspace(project)
    try:
        session = get_code_engine().apply_bug_patch(
            session_id=payload.session_id,
            project_path=workspace,
            approved=payload.approved,
            patched_content_override=payload.patched_content_override,
        )
    except SecurityBoundaryError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    BackendModuleCoordinator().record_bug_patch_decision(
        db,
        project_id=project.id,
        session_id=payload.session_id,
        status_str="approved",
        actor_id=current_user.id,
        details_update={
            "patch_applied": True,
            "regression_status": session.get("regression_status"),
        },
    )
    return BugPatchActionResponse(**session)


@router.post("/rollback", response_model=BugPatchActionResponse)
def rollback_bug_patch(
    payload: BugRollbackRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BugPatchActionResponse:
    project = get_accessible_project(
        db, payload.project_id, current_user, require_write=True
    )
    workspace = resolve_project_workspace(project)
    try:
        session = get_code_engine().rollback_bug_patch(
            session_id=payload.session_id,
            project_path=workspace,
        )
    except ValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    BackendModuleCoordinator().record_bug_patch_decision(
        db,
        project_id=project.id,
        session_id=payload.session_id,
        status_str="rolled_back",
        actor_id=current_user.id,
        details_update={"rolled_back": True},
    )
    return BugPatchActionResponse(**session)
