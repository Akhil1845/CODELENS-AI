"""Semantic-versioned release management endpoints (/api/v1/releases)."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.app.audit.service import AuditService
from backend.app.database.session import get_db
from backend.app.dependencies.auth import get_accessible_project, get_current_user
from backend.app.models.entities import ReleaseRecord, User

router = APIRouter(prefix="/releases", tags=["Releases"])
_audit = AuditService()


class ReleaseCreateRequest(BaseModel):
    project_id: str = Field(min_length=1, max_length=64)
    version: str = Field(min_length=3, max_length=40, pattern=r"^v?\d+\.\d+\.\d+(?:[-+][A-Za-z0-9._-]+)?$")
    title: str = Field(min_length=2, max_length=200)
    changelog: str = Field(default="", max_length=20_000)


class ReleaseResponse(BaseModel):
    id: str
    project_id: str
    version: str
    title: str
    changelog: str
    status: str
    created_by: str
    approved_by: str | None
    published_at: datetime | None
    created_at: datetime


def _serialize(rel: ReleaseRecord) -> ReleaseResponse:
    return ReleaseResponse(
        id=rel.id,
        project_id=rel.project_id,
        version=rel.version,
        title=rel.title,
        changelog=rel.changelog,
        status=rel.status,
        created_by=rel.created_by,
        approved_by=rel.approved_by,
        published_at=rel.published_at,
        created_at=rel.created_at,
    )


@router.get("", response_model=list[ReleaseResponse])
def list_releases(
    project_id: str = Query(..., min_length=1),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[ReleaseResponse]:
    project = get_accessible_project(db, project_id, current_user)
    rows = (
        db.query(ReleaseRecord)
        .filter(ReleaseRecord.project_id == project.id)
        .order_by(ReleaseRecord.created_at.desc())
        .all()
    )
    return [_serialize(r) for r in rows]


@router.post("", response_model=ReleaseResponse, status_code=201)
def create_release(
    payload: ReleaseCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ReleaseResponse:
    project = get_accessible_project(db, payload.project_id, current_user, require_write=True)
    rel = ReleaseRecord(
        project_id=project.id,
        version=payload.version.strip(),
        title=payload.title.strip(),
        changelog=payload.changelog.strip(),
        status="draft",
        created_by=current_user.id,
    )
    db.add(rel)
    db.flush()
    _audit.record(
        db,
        actor_id=current_user.id,
        project_id=project.id,
        action="release.created",
        resource_type="release",
        resource_id=rel.id,
        details={"version": rel.version, "title": rel.title},
    )
    db.commit()
    db.refresh(rel)
    return _serialize(rel)


@router.post("/{release_id}/publish", response_model=ReleaseResponse)
def publish_release(
    release_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ReleaseResponse:
    rel = db.query(ReleaseRecord).filter(ReleaseRecord.id == release_id).first()
    if not rel:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Release not found.")
    get_accessible_project(db, rel.project_id, current_user, require_manage=True)
    rel.status = "published"
    rel.approved_by = current_user.id
    rel.published_at = datetime.now(UTC)
    _audit.record(
        db,
        actor_id=current_user.id,
        project_id=rel.project_id,
        action="release.published",
        resource_type="release",
        resource_id=rel.id,
        details={"version": rel.version},
    )
    db.commit()
    db.refresh(rel)
    return _serialize(rel)
