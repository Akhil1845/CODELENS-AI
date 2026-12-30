"""Security scanning endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.app.database.session import get_db
from backend.app.dependencies.auth import get_accessible_project, get_current_user
from backend.app.models.entities import User
from backend.app.schemas.api import ProjectScopedRequest, SecurityScanReport
from backend.app.services.orchestration_bridge import (
    BackendModuleCoordinator,
    resolve_project_workspace,
)
from security_qa.compliance.legal_counsel import evaluate_legal_license_policy
from security_qa.service import get_security_qa_service

router = APIRouter(prefix="/security", tags=["Security & QA"])
_coordinator = BackendModuleCoordinator()


@router.post("/scan", response_model=SecurityScanReport)
def run_security_scan(
    payload: ProjectScopedRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SecurityScanReport:
    project = get_accessible_project(
        db, payload.project_id, current_user, require_write=True
    )
    workspace = resolve_project_workspace(project)
    report = get_security_qa_service().scan_project(project.id, workspace)
    _coordinator.persist_security_report(db, project, report)
    return report


@router.post("/sbom", response_model=dict)
def generate_sbom(
    payload: ProjectScopedRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    project = get_accessible_project(db, payload.project_id, current_user)
    workspace = resolve_project_workspace(project)
    return get_security_qa_service().generate_sbom(project.id, workspace)


@router.get("/scanners", response_model=dict)
def get_scanner_availability(
    current_user: User = Depends(get_current_user),
) -> dict:
    """Return availability and install guidance for external security scanners."""
    _ = current_user
    return get_security_qa_service().get_scanner_status()


@router.post("/accessibility", response_model=dict)
def run_accessibility_scan(
    payload: ProjectScopedRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Run WCAG 2.1 static accessibility checks on the project workspace."""
    project = get_accessible_project(db, payload.project_id, current_user)
    workspace = resolve_project_workspace(project)
    return get_security_qa_service().scan_accessibility(project.id, workspace)


class LegalCounselRequest(BaseModel):
    project_id: str = Field(min_length=1, max_length=128)
    policy: str = Field(
        default="copyleft_restricted",
        pattern="^(permissive_only|copyleft_restricted|commercial_ok)$",
    )


@router.post("/legal-review", response_model=dict)
def run_legal_license_counsel(
    payload: LegalCounselRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Evaluate open-source licenses against an organization policy (non-legal-advice check)."""
    project = get_accessible_project(db, payload.project_id, current_user)
    workspace = resolve_project_workspace(project)
    return evaluate_legal_license_policy(project.id, workspace, policy=payload.policy)
