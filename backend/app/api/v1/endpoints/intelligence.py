"""Project intelligence analysis endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.app.database.session import get_db
from backend.app.dependencies.auth import get_accessible_project, get_current_user
from backend.app.models.entities import User
from backend.app.schemas.api import IntelligenceReport, ProjectScopedRequest
from backend.app.services.orchestration_bridge import (
    BackendModuleCoordinator,
    resolve_project_workspace,
)
from intelligence.service import get_intelligence_service

router = APIRouter(prefix="/intelligence", tags=["Project Intelligence"])
_coordinator = BackendModuleCoordinator()


@router.post("/analyze", response_model=IntelligenceReport)
def analyze_project_intelligence(
    payload: ProjectScopedRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> IntelligenceReport:
    project = get_accessible_project(
        db, payload.project_id, current_user, require_write=True
    )
    workspace = resolve_project_workspace(project)
    report = get_intelligence_service().analyze_project(project.id, workspace)
    _coordinator.persist_intelligence_report(db, project, report)
    return report
