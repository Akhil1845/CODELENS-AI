"""Repository import endpoint supporting GitHub URLs, local paths, and natural-language specs."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.app.database.session import get_db
from backend.app.dependencies.auth import get_accessible_organization, get_current_user
from backend.app.dependencies.services import get_import_manager
from backend.app.models.entities import User
from backend.app.repository.service import RepositoryImportManager
from backend.app.schemas.api import ProjectImportRequest, ProjectImportResponse, ProjectResponse
from backend.app.services.orchestration_bridge import BackendModuleCoordinator

router = APIRouter(prefix="/projects", tags=["Repository Imports"])
_coordinator = BackendModuleCoordinator()


@router.post("/import", response_model=ProjectImportResponse, status_code=201)
def import_project(
    payload: ProjectImportRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    import_manager: RepositoryImportManager = Depends(get_import_manager),
) -> ProjectImportResponse:
    organization_id = payload.organization_id or current_user.organization_id
    if organization_id:
        get_accessible_organization(db, organization_id, current_user)
    project, details = import_manager.import_project(
        db,
        name=payload.name,
        source_type=payload.source_type,
        source_uri=payload.source_uri,
        description=payload.description,
        branch=payload.branch,
        owner_id=current_user.id if current_user else None,
        organization_id=organization_id,
    )
    indexing = None
    if payload.auto_index and project.workspace_path and details.get("synced_files", 0):
        from knowledge_engine.service import get_knowledge_service

        knowledge = get_knowledge_service()
        indexing, docs_meta = knowledge.ingest_project_with_metadata(
            project.id, project.workspace_path
        )
        _coordinator.persist_knowledge_metadata(db, project.id, docs_meta)

    return ProjectImportResponse(
        project=ProjectResponse.model_validate(project),
        import_details=details,
        indexing=indexing,
    )
