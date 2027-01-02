"""Plugin governance & approval endpoints (/api/v1/plugins)."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.app.audit.service import AuditService
from backend.app.database.session import get_db
from backend.app.dependencies.auth import get_current_user
from backend.app.models.entities import PluginRecord, User
from shared.enums import UserRole

router = APIRouter(prefix="/plugins", tags=["Plugin Governance"])
_audit = AuditService()


class PluginRegisterRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    version: str = Field(default="0.1.0", max_length=40)
    description: str = Field(default="", max_length=400)
    permissions: list[str] = Field(default_factory=list, max_length=20)


class PluginResponse(BaseModel):
    id: str
    name: str
    version: str
    description: str
    permissions: list[str]
    status: str
    owner_id: str
    approved_by: str | None
    created_at: datetime


def _serialize(p: PluginRecord) -> PluginResponse:
    return PluginResponse(
        id=p.id,
        name=p.name,
        version=p.version,
        description=p.description,
        permissions=list(p.permissions or []),
        status=p.status,
        owner_id=p.owner_id,
        approved_by=p.approved_by,
        created_at=p.created_at,
    )


@router.get("", response_model=list[PluginResponse])
def list_plugins(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[PluginResponse]:
    query = db.query(PluginRecord)
    if current_user.role != UserRole.ADMIN.value:
        query = query.filter(PluginRecord.owner_id == current_user.id)
    return [_serialize(p) for p in query.order_by(PluginRecord.created_at.desc()).all()]


@router.post("", response_model=PluginResponse, status_code=201)
def register_plugin(
    payload: PluginRegisterRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> PluginResponse:
    plugin = PluginRecord(
        name=payload.name.strip(),
        version=payload.version.strip(),
        description=payload.description.strip(),
        permissions=[p.strip() for p in payload.permissions if p.strip()],
        status="pending_review",
        owner_id=current_user.id,
    )
    db.add(plugin)
    db.flush()
    _audit.record(
        db,
        actor_id=current_user.id,
        project_id=None,
        action="plugin.registered",
        resource_type="plugin",
        resource_id=plugin.id,
        details={"name": plugin.name, "permissions": plugin.permissions},
    )
    db.commit()
    db.refresh(plugin)
    return _serialize(plugin)


@router.post("/{plugin_id}/approve", response_model=PluginResponse)
def approve_plugin(
    plugin_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> PluginResponse:
    if current_user.role != UserRole.ADMIN.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only an independent administrator can approve plugins.",
        )
    plugin = db.query(PluginRecord).filter(PluginRecord.id == plugin_id).first()
    if not plugin:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Plugin not found.")
    if plugin.owner_id == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Plugin owners cannot approve their own submissions.",
        )
    if plugin.status != "pending_review":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Plugin cannot be approved from status '{plugin.status}'.",
        )
    plugin.status = "enabled"
    plugin.approved_by = current_user.id
    _audit.record(
        db,
        actor_id=current_user.id,
        project_id=None,
        action="plugin.approved",
        resource_type="plugin",
        resource_id=plugin.id,
        details={"name": plugin.name},
    )
    db.commit()
    db.refresh(plugin)
    return _serialize(plugin)


@router.post("/{plugin_id}/revoke", response_model=PluginResponse)
def revoke_plugin(
    plugin_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> PluginResponse:
    plugin = db.query(PluginRecord).filter(PluginRecord.id == plugin_id).first()
    if not plugin:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Plugin not found.")
    if plugin.owner_id != current_user.id and current_user.role != UserRole.ADMIN.value:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Plugin not found.")
    plugin.status = "revoked"
    _audit.record(
        db,
        actor_id=current_user.id,
        project_id=None,
        action="plugin.revoked",
        resource_type="plugin",
        resource_id=plugin.id,
        details={"name": plugin.name},
    )
    db.commit()
    db.refresh(plugin)
    return _serialize(plugin)
