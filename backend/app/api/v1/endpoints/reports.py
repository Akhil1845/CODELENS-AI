"""Technical report export and retrieval endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.app.database.session import get_db
from backend.app.dependencies.services import get_project_service
from backend.app.models.entities import AnalysisReport
from backend.app.projects.service import ProjectService

router = APIRouter(prefix="/reports", tags=["Reports"])


@router.get("/{project_id}", response_model=list[dict])
def list_project_reports(
    project_id: str,
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
) -> list[dict]:
    project = project_service.get_project(db, project_id)
    reports = (
        db.query(AnalysisReport)
        .filter(AnalysisReport.project_id == project.id)
        .order_by(AnalysisReport.created_at.desc())
        .all()
    )
    return [
        {
            "id": r.id,
            "project_id": r.project_id,
            "report_type": r.report_type,
            "evidence_status": r.evidence_status,
            "summary": r.summary,
            "payload": r.payload,
            "created_at": r.created_at.isoformat(),
        }
        for r in reports
    ]
