"""Debugging and stack trace inspection endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.app.database.session import get_db
from backend.app.dependencies.auth import get_accessible_project, get_current_user
from backend.app.models.entities import User
from backend.app.schemas.api import DebugTraceRequest, DebugTraceResponse
from backend.app.services.orchestration_bridge import resolve_project_workspace
from code_engine.debugger.trace_parser import parse_stack_trace
from code_engine.service import get_code_engine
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


class BugReproduceRequest(BaseModel):
    project_id: str = Field(min_length=1, max_length=128)
    bug_description: str = Field(min_length=1, max_length=2000)
    reproduction_code: str | None = Field(default=None, max_length=20000)
    entrypoint: str | None = Field(default=None, max_length=500)
    expected_output: str | None = Field(default=None, max_length=5000)


@router.post("/reproduce", response_model=dict)
def reproduce_bug(
    payload: BugReproduceRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    project = get_accessible_project(
        db, payload.project_id, current_user, require_write=True
    )
    workspace = resolve_project_workspace(project)
    return get_code_engine().reproduce_bug(
        project_id=project.id,
        project_path=workspace,
        bug_description=payload.bug_description,
        reproduction_code=payload.reproduction_code,
        entrypoint=payload.entrypoint,
        expected_output=payload.expected_output,
    )
