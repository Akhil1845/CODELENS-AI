"""Organization management service."""

from __future__ import annotations

from sqlalchemy.orm import Session

from backend.app.models.entities import Organization
from shared.exceptions import ValidationError


class OrganizationService:
    """Manages multi-tenant organization entities."""

    def create_organization(self, db: Session, *, name: str, slug: str) -> Organization:
        clean_slug = slug.strip().lower()
        if db.query(Organization).filter(Organization.slug == clean_slug).first():
            raise ValidationError(f"Organization slug '{clean_slug}' already exists.")
        org = Organization(name=name.strip(), slug=clean_slug)
        db.add(org)
        db.commit()
        db.refresh(org)
        return org

    def list_organizations(self, db: Session) -> list[Organization]:
        return db.query(Organization).order_by(Organization.created_at.desc()).all()
