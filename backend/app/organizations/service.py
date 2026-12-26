"""Organization management service."""

from __future__ import annotations

from sqlalchemy.orm import Session

from backend.app.models.entities import (
    Organization,
    OrganizationMembership,
    User,
)
from shared.enums import UserRole
from shared.exceptions import ResourceNotFoundError, ValidationError


class OrganizationService:
    """Manages multi-tenant organization entities."""

    def create_organization(
        self, db: Session, *, name: str, slug: str, owner: User
    ) -> Organization:
        clean_slug = slug.strip().lower()
        if db.query(Organization).filter(Organization.slug == clean_slug).first():
            raise ValidationError(f"Organization slug '{clean_slug}' already exists.")
        org = Organization(name=name.strip(), slug=clean_slug)
        db.add(org)
        db.flush()
        db.add(
            OrganizationMembership(
                organization_id=org.id,
                user_id=owner.id,
                role=UserRole.OWNER.value,
            )
        )
        if owner.organization_id is None:
            owner.organization_id = org.id
        db.commit()
        db.refresh(org)
        return org

    def list_organizations(self, db: Session, user: User) -> list[tuple[Organization, str]]:
        memberships = (
            db.query(OrganizationMembership)
            .filter(OrganizationMembership.user_id == user.id)
            .all()
        )
        organizations = [
            (membership.organization, membership.role) for membership in memberships
        ]
        if user.organization_id and all(
            organization.id != user.organization_id for organization, _ in organizations
        ):
            legacy_org = (
                db.query(Organization)
                .filter(Organization.id == user.organization_id)
                .first()
            )
            if legacy_org:
                organizations.append((legacy_org, user.role))
        return organizations

    def list_members(self, db: Session, organization_id: str) -> list[OrganizationMembership]:
        if not db.query(Organization).filter(Organization.id == organization_id).first():
            raise ResourceNotFoundError(f"Organization '{organization_id}' not found.")
        return (
            db.query(OrganizationMembership)
            .filter(OrganizationMembership.organization_id == organization_id)
            .order_by(OrganizationMembership.created_at.asc())
            .all()
        )

    def add_member(
        self,
        db: Session,
        *,
        organization_id: str,
        email: str,
        role: str,
    ) -> OrganizationMembership:
        organization = (
            db.query(Organization).filter(Organization.id == organization_id).first()
        )
        if not organization:
            raise ResourceNotFoundError(f"Organization '{organization_id}' not found.")
        user = db.query(User).filter(User.email == email.strip().lower()).first()
        if not user:
            raise ResourceNotFoundError("User must register before being added to an organization.")
        existing = (
            db.query(OrganizationMembership)
            .filter(
                OrganizationMembership.organization_id == organization_id,
                OrganizationMembership.user_id == user.id,
            )
            .first()
        )
        if existing:
            raise ValidationError("User is already a member of this organization.")
        membership = OrganizationMembership(
            organization_id=organization_id,
            user_id=user.id,
            role=role,
        )
        db.add(membership)
        db.commit()
        db.refresh(membership)
        return membership
