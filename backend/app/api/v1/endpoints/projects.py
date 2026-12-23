"""Project CRUD, ZIP upload, file listing, and aggregated report endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, UploadFile
from sqlalchemy.orm import Session

from backend.app.database.session import get_db
from backend.app.dependencies.auth import get_optional_current_user
from backend.app.dependencies.services import get_import_manager, get_project_service
from backend.app.models.entities import (
    AgentExecution,
    AnalysisReport,
    FindingRecord,
    ProjectFile,
    User,
)
from backend.app.projects.service import ProjectService
from backend.app.repository.service import RepositoryImportManager
from backend.app.schemas.api import (
    AggregateProjectReportResponse,
    CreateProjectRequest,
    ProjectFileResponse,
    ProjectResponse,
)

router = APIRouter(prefix="/projects", tags=["Projects"])


@router.get("", response_model=list[ProjectResponse])
def list_projects(
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
) -> list[ProjectResponse]:
    return [ProjectResponse.model_validate(p) for p in project_service.list_projects(db)]


@router.post("", response_model=ProjectResponse, status_code=201)
def create_project(
    payload: CreateProjectRequest,
    db: Session = Depends(get_db),
    current_user: User | None = Depends(get_optional_current_user),
    project_service: ProjectService = Depends(get_project_service),
) -> ProjectResponse:
    project = project_service.create_project(
        db,
        name=payload.name,
        source_type=payload.source_type,
        description=payload.description,
        source_uri=payload.source_uri,
        owner_id=current_user.id if current_user else None,
    )
    return ProjectResponse.model_validate(project)


@router.get("/{project_id}", response_model=ProjectResponse)
def get_project(
    project_id: str,
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
) -> ProjectResponse:
    return ProjectResponse.model_validate(project_service.get_project(db, project_id))


@router.post("/{project_id}/upload", response_model=dict)
async def upload_project_archive(
    project_id: str,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
    import_manager: RepositoryImportManager = Depends(get_import_manager),
) -> dict:
    project = project_service.get_project(db, project_id)
    content = await file.read()
    synced_files = import_manager.import_zip_bytes(
        db,
        project=project,
        filename=file.filename or "upload.zip",
        content=content,
    )
    return {
        "project_id": project.id,
        "status": project.status,
        "synced_files": synced_files,
        "filename": file.filename,
    }


@router.get("/{project_id}/files", response_model=list[ProjectFileResponse])
def list_project_files(
    project_id: str,
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
) -> list[ProjectFileResponse]:
    project = project_service.get_project(db, project_id)
    files = (
        db.query(ProjectFile)
        .filter(ProjectFile.project_id == project.id)
        .order_by(ProjectFile.relative_path.asc())
        .all()
    )
    return [ProjectFileResponse.model_validate(f) for f in files]


@router.get("/{project_id}/report", response_model=AggregateProjectReportResponse)
def get_project_aggregate_report(
    project_id: str,
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
) -> AggregateProjectReportResponse:
    project = project_service.get_project(db, project_id)
    reports = (
        db.query(AnalysisReport)
        .filter(AnalysisReport.project_id == project.id)
        .order_by(AnalysisReport.created_at.desc())
        .all()
    )
    findings = (
        db.query(FindingRecord)
        .filter(FindingRecord.project_id == project.id)
        .order_by(FindingRecord.created_at.desc())
        .all()
    )
    executions = (
        db.query(AgentExecution)
        .filter(AgentExecution.project_id == project.id)
        .order_by(AgentExecution.started_at.desc())
        .all()
    )
    return AggregateProjectReportResponse(
        project=ProjectResponse.model_validate(project),
        reports=[
            {
                "id": r.id,
                "report_type": r.report_type,
                "evidence_status": r.evidence_status,
                "summary": r.summary,
                "payload": r.payload,
                "created_at": r.created_at.isoformat(),
            }
            for r in reports
        ],
        findings=[
            {
                "id": f.id,
                "category": f.category,
                "severity": f.severity,
                "evidence_status": f.evidence_status,
                "title": f.title,
                "description": f.description,
                "file_path": f.file_path,
                "line_start": f.line_start,
                "line_end": f.line_end,
                "recommendation": f.recommendation,
                "evidence": f.evidence,
            }
            for f in findings
        ],
        agent_executions=[
            {
                "id": e.id,
                "workflow_name": e.workflow_name,
                "status": e.status,
                "instruction": e.instruction,
                "execution_plan": e.execution_plan,
                "started_at": e.started_at.isoformat(),
                "completed_at": e.completed_at.isoformat() if e.completed_at else None,
            }
            for e in executions
        ],
    )
