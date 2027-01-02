"""Organization and membership management endpoints."""

from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.app.database.session import get_db
from backend.app.dependencies.auth import get_current_user, get_organization_role
from backend.app.models.entities import OrgFederationTrustRecord, User
from backend.app.organizations.service import OrganizationService
from backend.app.schemas.api import (
    AddOrganizationMemberRequest,
    CreateOrganizationRequest,
    OrganizationMemberResponse,
    OrganizationResponse,
)
from shared.enums import UserRole
from shared.exceptions import ValidationError

router = APIRouter(prefix="/organizations", tags=["Organizations"])
_organization_service = OrganizationService()


@router.post("", response_model=OrganizationResponse, status_code=201)
def create_organization(
    payload: CreateOrganizationRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrganizationResponse:
    name = payload.name.strip()
    slug = re.sub(r"[^a-z0-9-]+", "-", name.lower()).strip("-")
    if not slug:
        raise ValidationError("Organization name must contain letters or numbers.")
    organization = _organization_service.create_organization(
        db, name=name, slug=slug, owner=current_user
    )
    return OrganizationResponse(
        id=organization.id,
        name=organization.name,
        slug=organization.slug,
        role=UserRole.OWNER,
        created_at=organization.created_at,
    )


@router.get("/me", response_model=list[OrganizationResponse])
def list_my_organizations(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[OrganizationResponse]:
    return [
        OrganizationResponse(
            id=organization.id,
            name=organization.name,
            slug=organization.slug,
            role=UserRole(role),
            created_at=organization.created_at,
        )
        for organization, role in _organization_service.list_organizations(db, current_user)
    ]


@router.get("/{organization_id}/members", response_model=list[OrganizationMemberResponse])
def list_organization_members(
    organization_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[OrganizationMemberResponse]:
    if not get_organization_role(db, organization_id, current_user):
        raise HTTPException(status_code=404, detail="Organization not found.")
    memberships = _organization_service.list_members(db, organization_id)
    return [
        OrganizationMemberResponse(
            user_id=membership.user.id,
            email=membership.user.email,
            full_name=membership.user.full_name,
            role=membership.role,
            created_at=membership.created_at,
        )
        for membership in memberships
    ]


@router.post(
    "/{organization_id}/members",
    response_model=OrganizationMemberResponse,
    status_code=201,
)
def add_organization_member(
    organization_id: str,
    payload: AddOrganizationMemberRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrganizationMemberResponse:
    role = get_organization_role(db, organization_id, current_user)
    if role not in {
        UserRole.ADMIN.value,
        UserRole.OWNER.value,
        UserRole.MAINTAINER.value,
    }:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions.")
    membership = _organization_service.add_member(
        db,
        organization_id=organization_id,
        email=payload.email,
        role=payload.role,
    )
    return OrganizationMemberResponse(
        user_id=membership.user.id,
        email=membership.user.email,
        full_name=membership.user.full_name,
        role=membership.role,
        created_at=membership.created_at,
    )


class FederationTrustRequest(BaseModel):
    target_org_slug: str = Field(min_length=2, max_length=120)
    scopes: list[str] = Field(default_factory=lambda: ["reports", "plugins"])


@router.get("/{organization_id}/federation", response_model=list[dict])
def list_federation_trusts(
    organization_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    get_organization_role(db, organization_id, current_user)
    rows = (
        db.query(OrgFederationTrustRecord)
        .filter(OrgFederationTrustRecord.source_org_id == organization_id)
        .order_by(OrgFederationTrustRecord.created_at.desc())
        .all()
    )
    return [
        {
            "id": r.id,
            "source_org_id": r.source_org_id,
            "target_org_slug": r.target_org_slug,
            "scopes": r.scopes,
            "status": r.status,
        }
        for r in rows
    ]


@router.post("/{organization_id}/federation", response_model=dict, status_code=201)
def create_federation_trust(
    organization_id: str,
    payload: FederationTrustRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    role = get_organization_role(db, organization_id, current_user)
    if role not in {UserRole.OWNER.value, UserRole.ADMIN.value}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only organization owners or admins can configure federation trust.",
        )
    row = OrgFederationTrustRecord(
        source_org_id=organization_id,
        target_org_slug=payload.target_org_slug.strip().lower(),
        scopes=payload.scopes,
        status="active",
        created_by=current_user.id,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return {
        "id": row.id,
        "source_org_id": row.source_org_id,
        "target_org_slug": row.target_org_slug,
        "scopes": row.scopes,
        "status": row.status,
    }
