"""Shared RAG knowledge engine endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.app.database.session import get_db
from backend.app.dependencies.auth import get_accessible_project, get_current_user
from backend.app.models.entities import User
from backend.app.schemas.api import (
    IndexingSummary,
    KnowledgeRetrieveRequest,
    ProjectScopedRequest,
    RetrievalResponse,
)
from backend.app.services.orchestration_bridge import (
    BackendModuleCoordinator,
    resolve_project_workspace,
)
from knowledge_engine.service import get_knowledge_service

router = APIRouter(prefix="/knowledge", tags=["RAG Knowledge Engine"])
_coordinator = BackendModuleCoordinator()


@router.post("/ingest", response_model=IndexingSummary)
def ingest_project_knowledge(
    payload: ProjectScopedRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> IndexingSummary:
    project = get_accessible_project(
        db, payload.project_id, current_user, require_write=True
    )
    workspace = resolve_project_workspace(project)
    summary, docs_meta = get_knowledge_service().ingest_project_with_metadata(
        project.id, workspace
    )
    _coordinator.persist_knowledge_metadata(db, project.id, docs_meta)
    return summary


@router.post("/retrieve", response_model=RetrievalResponse)
def retrieve_project_knowledge(
    payload: KnowledgeRetrieveRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RetrievalResponse:
    project = get_accessible_project(db, payload.project_id, current_user)
    return get_knowledge_service().retrieve_context(
        project.id,
        payload.query,
        top_k=payload.top_k,
        use_reranker=payload.use_reranker,
        file_filter=payload.file_filter,
    )


@router.post("/{project_id}/reindex", response_model=IndexingSummary)
def reindex_project_knowledge(
    project_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> IndexingSummary:
    project = get_accessible_project(db, project_id, current_user, require_write=True)
    workspace = resolve_project_workspace(project)
    summary, docs_meta = get_knowledge_service().reindex_project_with_metadata(
        project.id, workspace
    )
    _coordinator.persist_knowledge_metadata(db, project.id, docs_meta)
    return summary


@router.delete("/{project_id}", response_model=dict)
def delete_project_knowledge(
    project_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    project = get_accessible_project(db, project_id, current_user, require_write=True)
    deleted = get_knowledge_service().delete_project_index(project.id)
    return {"project_id": project.id, "deleted_chunks": deleted}
