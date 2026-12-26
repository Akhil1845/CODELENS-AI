"""Project CRUD, ZIP upload, file listing, and aggregated report endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.database.session import get_db
from backend.app.dependencies.auth import (
    get_accessible_organization,
    get_accessible_project,
    get_current_user,
    list_accessible_projects,
)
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
    DeleteProjectRequest,
    ProjectFileResponse,
    ProjectResponse,
    UpdateProjectRequest,
)
from shared.exceptions import SecurityBoundaryError

router = APIRouter(prefix="/projects", tags=["Projects"])


@router.get("", response_model=list[ProjectResponse])
def list_projects(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ProjectResponse]:
    return [
        ProjectResponse.model_validate(p)
        for p in list_accessible_projects(db, current_user)
    ]


@router.post("", response_model=ProjectResponse, status_code=201)
def create_project(
    payload: CreateProjectRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    project_service: ProjectService = Depends(get_project_service),
) -> ProjectResponse:
    organization_id = payload.organization_id or current_user.organization_id
    if organization_id:
        get_accessible_organization(db, organization_id, current_user)
    project = project_service.create_project(
        db,
        name=payload.name,
        source_type=payload.source_type,
        description=payload.description,
        source_uri=payload.source_uri,
        owner_id=current_user.id,
        organization_id=organization_id,
    )
    return ProjectResponse.model_validate(project)


@router.get("/{project_id}", response_model=ProjectResponse)
def get_project(
    project_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProjectResponse:
    project = get_accessible_project(db, project_id, current_user)
    return ProjectResponse.model_validate(project)


@router.patch("/{project_id}", response_model=ProjectResponse)
def update_project(
    project_id: str,
    payload: UpdateProjectRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
) -> ProjectResponse:
    project = get_accessible_project(db, project_id, current_user, require_write=True)
    fields = payload.model_fields_set
    updated = project_service.update_project(
        db,
        project,
        name=payload.name,
        description=payload.description,
        source_uri=payload.source_uri,
        actor_id=current_user.id,
        update_description="description" in fields,
        update_source_uri="source_uri" in fields,
    )
    return ProjectResponse.model_validate(updated)


@router.delete("/{project_id}", response_model=dict)
def delete_project(
    project_id: str,
    payload: DeleteProjectRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
) -> dict[str, bool | str]:
    project = get_accessible_project(db, project_id, current_user, require_manage=True)
    if payload.confirm_project_name != project.name:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Project name confirmation does not match.",
        )
    project_service.delete_project(db, project, actor_id=current_user.id)
    return {"project_id": project_id, "deleted": True}


@router.post("/{project_id}/upload", response_model=dict)
async def upload_project_archive(
    project_id: str,
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    import_manager: RepositoryImportManager = Depends(get_import_manager),
) -> dict:
    project = get_accessible_project(db, project_id, current_user, require_write=True)
    filename = file.filename or "upload.zip"
    target = import_manager.storage.get_upload_path(project.id, filename)
    complete = False
    size = 0
    try:
        with target.open("wb") as destination:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > get_settings().max_upload_bytes:
                    raise SecurityBoundaryError(
                        f"Upload exceeds maximum allowed size "
                        f"({get_settings().max_upload_bytes} bytes)."
                    )
                destination.write(chunk)
        synced_files = import_manager.import_zip_path(
            db, project=project, archive_path=target
        )
        complete = True
    finally:
        if not complete and target.exists():
            target.unlink()
    return {
        "project_id": project.id,
        "status": project.status,
        "synced_files": synced_files,
        "filename": file.filename,
    }


@router.get("/{project_id}/files", response_model=list[ProjectFileResponse])
def list_project_files(
    project_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ProjectFileResponse]:
    project = get_accessible_project(db, project_id, current_user)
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
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AggregateProjectReportResponse:
    project = get_accessible_project(db, project_id, current_user)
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
