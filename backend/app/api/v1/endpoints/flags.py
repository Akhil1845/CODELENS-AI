"""Feature flag management endpoints (/api/v1/flags)."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.app.audit.service import AuditService
from backend.app.database.session import get_db
from backend.app.dependencies.auth import get_accessible_project, get_current_user
from backend.app.models.entities import FeatureFlag, User
from shared.enums import UserRole

router = APIRouter(prefix="/flags", tags=["Feature Flags"])
_audit = AuditService()


class FeatureFlagCreateRequest(BaseModel):
    key: str = Field(min_length=2, max_length=120, pattern=r"^[a-zA-Z0-9._-]+$")
    description: str = Field(default="", max_length=400)
    environment: Literal["development", "staging", "production"] = "development"
    enabled: bool = False
    rollout_percentage: int = Field(default=100, ge=0, le=100)
    project_id: str | None = Field(default=None, max_length=64)


class FeatureFlagUpdateRequest(BaseModel):
    enabled: bool | None = None
    rollout_percentage: int | None = Field(default=None, ge=0, le=100)
    description: str | None = Field(default=None, max_length=400)


class FeatureFlagResponse(BaseModel):
    id: str
    key: str
    description: str
    environment: str
    enabled: bool
    rollout_percentage: int
    project_id: str | None
    owner_id: str


def _serialize(flag: FeatureFlag) -> FeatureFlagResponse:
    return FeatureFlagResponse(
        id=flag.id,
        key=flag.key,
        description=flag.description,
        environment=flag.environment,
        enabled=flag.enabled,
        rollout_percentage=flag.rollout_percentage,
        project_id=flag.project_id,
        owner_id=flag.owner_id,
    )


@router.get("", response_model=list[FeatureFlagResponse])
def list_flags(
    project_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[FeatureFlagResponse]:
    query = db.query(FeatureFlag)
    if project_id:
        project = get_accessible_project(db, project_id, current_user)
        query = query.filter(FeatureFlag.project_id == project.id)
    elif current_user.role != UserRole.ADMIN.value:
        query = query.filter(FeatureFlag.owner_id == current_user.id)
    return [_serialize(item) for item in query.order_by(FeatureFlag.created_at.desc()).all()]


@router.post("", response_model=FeatureFlagResponse, status_code=201)
def create_flag(
    payload: FeatureFlagCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> FeatureFlagResponse:
    project_id: str | None = None
    if payload.project_id:
        project = get_accessible_project(db, payload.project_id, current_user, require_write=True)
        project_id = project.id
    flag = FeatureFlag(
        key=payload.key.strip(),
        description=payload.description.strip(),
        environment=payload.environment,
        enabled=payload.enabled,
        rollout_percentage=payload.rollout_percentage,
        project_id=project_id,
        owner_id=current_user.id,
    )
    db.add(flag)
    db.flush()
    _audit.record(
        db,
        actor_id=current_user.id,
        project_id=project_id,
        action="feature_flag.created",
        resource_type="feature_flag",
        resource_id=flag.id,
        details={"key": flag.key, "environment": flag.environment, "enabled": flag.enabled},
    )
    db.commit()
    db.refresh(flag)
    return _serialize(flag)


@router.patch("/{flag_id}", response_model=FeatureFlagResponse)
def update_flag(
    flag_id: str,
    payload: FeatureFlagUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> FeatureFlagResponse:
    flag = db.query(FeatureFlag).filter(FeatureFlag.id == flag_id).first()
    if not flag:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Feature flag not found.")
    if flag.project_id:
        get_accessible_project(db, flag.project_id, current_user, require_write=True)
    elif flag.owner_id != current_user.id and current_user.role != UserRole.ADMIN.value:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Feature flag not found.")

    if payload.enabled is not None:
        flag.enabled = payload.enabled
    if payload.rollout_percentage is not None:
        flag.rollout_percentage = payload.rollout_percentage
    if payload.description is not None:
        flag.description = payload.description.strip()

    _audit.record(
        db,
        actor_id=current_user.id,
        project_id=flag.project_id,
        action="feature_flag.updated",
        resource_type="feature_flag",
        resource_id=flag.id,
        details={"key": flag.key, "enabled": flag.enabled, "rollout": flag.rollout_percentage},
    )
    db.commit()
    db.refresh(flag)
    return _serialize(flag)


@router.delete("/{flag_id}", status_code=204)
def delete_flag(
    flag_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> None:
    flag = db.query(FeatureFlag).filter(FeatureFlag.id == flag_id).first()
    if not flag:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Feature flag not found.")
    if flag.project_id:
        get_accessible_project(db, flag.project_id, current_user, require_manage=True)
    elif flag.owner_id != current_user.id and current_user.role != UserRole.ADMIN.value:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Feature flag not found.")
    db.delete(flag)
    db.commit()
