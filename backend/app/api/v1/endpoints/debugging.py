"""Debugging and stack trace inspection endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.app.database.session import get_db
from backend.app.dependencies.auth import get_accessible_project, get_current_user
from backend.app.models.entities import User
from backend.app.schemas.api import DebugTraceRequest, DebugTraceResponse
from code_engine.debugger.trace_parser import parse_stack_trace
from shared.enums import EvidenceStatus

router = APIRouter(prefix="/debugging", tags=["Debugging"])


@router.post("/analyze-trace", response_model=DebugTraceResponse)
def analyze_stack_trace(
    payload: DebugTraceRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DebugTraceResponse:
    project = get_accessible_project(db, payload.project_id, current_user)
    parsed = parse_stack_trace(payload.traceback_text)
    status = (
        EvidenceStatus.SOURCE_CONFIRMED
        if parsed["frames"] or parsed["exception_type"]
        else EvidenceStatus.NOT_DETECTED
    )
    return DebugTraceResponse(
        project_id=project.id,
        exception_type=parsed["exception_type"],
        exception_message=parsed["exception_message"],
        frames=parsed["frames"],
        status=status,
    )
