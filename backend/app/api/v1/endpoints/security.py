"""Security scanning endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.app.database.session import get_db
from backend.app.dependencies.services import get_project_service
from backend.app.projects.service import ProjectService
from backend.app.schemas.api import ProjectScopedRequest, SecurityScanReport
from backend.app.services.orchestration_bridge import (
    BackendModuleCoordinator,
    resolve_project_workspace,
)
from security_qa.service import get_security_qa_service

router = APIRouter(prefix="/security", tags=["Security & QA"])
_coordinator = BackendModuleCoordinator()


@router.post("/scan", response_model=SecurityScanReport)
def run_security_scan(
    payload: ProjectScopedRequest,
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
) -> SecurityScanReport:
    project = project_service.get_project(db, payload.project_id)
    workspace = resolve_project_workspace(project)
    report = get_security_qa_service().scan_project(project.id, workspace)
    _coordinator.persist_security_report(db, project, report)
    return report
