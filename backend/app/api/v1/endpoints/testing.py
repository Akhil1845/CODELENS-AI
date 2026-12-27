"""Automated testing and test scaffolding endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.app.database.session import get_db
from backend.app.dependencies.services import get_project_service
from backend.app.projects.service import ProjectService
from backend.app.schemas.api import ProjectScopedRequest, TestGenerateRequest, TestRunReport
from backend.app.services.orchestration_bridge import resolve_project_workspace
from security_qa.service import get_security_qa_service

router = APIRouter(prefix="/testing", tags=["Testing & QA"])


@router.post("/run", response_model=TestRunReport)
def run_project_tests(
    payload: ProjectScopedRequest,
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
) -> TestRunReport:
    project = project_service.get_project(db, payload.project_id)
    workspace = resolve_project_workspace(project)
    return get_security_qa_service().run_tests(project.id, workspace)


@router.post("/generate", response_model=dict)
def generate_test_suggestions(
    payload: TestGenerateRequest,
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
) -> dict:
    project = project_service.get_project(db, payload.project_id)
    workspace = resolve_project_workspace(project)
    return get_security_qa_service().generate_test_drafts(
        project.id, workspace, target_file=payload.target_file
    )
