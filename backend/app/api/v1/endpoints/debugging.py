"""Debugging and stack trace inspection endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.app.database.session import get_db
from backend.app.dependencies.services import get_project_service
from backend.app.projects.service import ProjectService
from backend.app.schemas.api import DebugTraceRequest, DebugTraceResponse
from code_engine.debugger.trace_parser import parse_stack_trace
from shared.enums import EvidenceStatus

router = APIRouter(prefix="/debugging", tags=["Debugging"])


@router.post("/analyze-trace", response_model=DebugTraceResponse)
def analyze_stack_trace(
    payload: DebugTraceRequest,
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
) -> DebugTraceResponse:
    project = project_service.get_project(db, payload.project_id)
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
