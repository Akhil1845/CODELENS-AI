"""Enterprise SAML / OIDC SSO provider configuration endpoints (/api/v1/sso)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from backend.app.audit.service import AuditService
from backend.app.database.session import get_db
from backend.app.dependencies.auth import get_current_user
from backend.app.models.entities import OrganizationMembership, SsoProviderConfig, User
from shared.enums import UserRole

router = APIRouter(prefix="/sso", tags=["Enterprise SSO"])
_audit = AuditService()


class SsoProviderCreateRequest(BaseModel):
    organization_id: str = Field(min_length=1, max_length=64)
    protocol: Literal["saml", "oidc"] = "saml"
    entity_id: str = Field(min_length=3, max_length=300)
    sso_url: str = Field(min_length=8, max_length=500)
    enabled: bool = False

    @field_validator("sso_url")
    @classmethod
    def _validate_https_url(cls, v: str) -> str:
        clean = v.strip()
        if not clean.startswith("https://"):
            raise ValueError("SSO URL must use https://")
        return clean


class SsoProviderResponse(BaseModel):
    id: str
    organization_id: str
    protocol: str
    entity_id: str
    sso_url: str
    enabled: bool
    created_at: datetime


def _ensure_org_access(
    db: Session,
    org_id: str,
    user: User,
    *,
    require_manage: bool = False,
) -> None:
    if user.role == UserRole.ADMIN.value:
        return
    mem = (
        db.query(OrganizationMembership)
        .filter(
            OrganizationMembership.organization_id == org_id,
            OrganizationMembership.user_id == user.id,
        )
        .first()
    )
    if not mem:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organization not found.")
    if require_manage and mem.role not in {UserRole.OWNER.value, UserRole.ADMIN.value}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization owner or admin permission required.",
        )


@router.get("/providers", response_model=list[SsoProviderResponse])
def list_sso_providers(
    organization_id: str = Query(..., min_length=1),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[SsoProviderResponse]:
    _ensure_org_access(db, organization_id, current_user)
    rows = (
        db.query(SsoProviderConfig)
        .filter(SsoProviderConfig.organization_id == organization_id)
        .order_by(SsoProviderConfig.created_at.desc())
        .all()
    )
    return [
        SsoProviderResponse(
            id=r.id,
            organization_id=r.organization_id,
            protocol=r.protocol,
            entity_id=r.entity_id,
            sso_url=r.sso_url,
            enabled=r.enabled,
            created_at=r.created_at,
        )
        for r in rows
    ]


@router.post("/providers", response_model=SsoProviderResponse, status_code=201)
def create_sso_provider(
    payload: SsoProviderCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> SsoProviderResponse:
    _ensure_org_access(db, payload.organization_id, current_user, require_manage=True)
    row = SsoProviderConfig(
        organization_id=payload.organization_id,
        protocol=payload.protocol,
        entity_id=payload.entity_id.strip(),
        sso_url=payload.sso_url,
        enabled=payload.enabled,
        created_by=current_user.id,
    )
    db.add(row)
    db.flush()
    _audit.record(
        db,
        actor_id=current_user.id,
        project_id=None,
        action="sso.provider_configured",
        resource_type="sso_provider",
        resource_id=row.id,
        details={"organization_id": row.organization_id, "protocol": row.protocol},
    )
    db.commit()
    db.refresh(row)
    return SsoProviderResponse(
        id=row.id,
        organization_id=row.organization_id,
        protocol=row.protocol,
        entity_id=row.entity_id,
        sso_url=row.sso_url,
        enabled=row.enabled,
        created_at=row.created_at,
    )
