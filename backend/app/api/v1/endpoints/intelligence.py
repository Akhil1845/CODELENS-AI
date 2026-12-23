"""Project intelligence analysis endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.app.database.session import get_db
from backend.app.dependencies.services import get_project_service
from backend.app.projects.service import ProjectService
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
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
) -> IntelligenceReport:
    project = project_service.get_project(db, payload.project_id)
    workspace = resolve_project_workspace(project)
    report = get_intelligence_service().analyze_project(project.id, workspace)
    _coordinator.persist_intelligence_report(db, project, report)
    return report
