"""Authentication domain service."""

from __future__ import annotations

from sqlalchemy.orm import Session

from backend.app.core.security import create_access_token, hash_password, verify_password
from backend.app.models.entities import Organization, User
from shared.enums import UserRole
from shared.exceptions import SecurityBoundaryError, ValidationError


class AuthService:
    """Handles user registration, login verification, and JWT issuance."""

    def register_user(
        self,
        db: Session,
        *,
        email: str,
        full_name: str,
        password: str,
        role: UserRole = UserRole.DEVELOPER,
        organization_name: str | None = None,
    ) -> tuple[User, str]:
        normalized_email = email.strip().lower()
        existing = db.query(User).filter(User.email == normalized_email).first()
        if existing:
            raise ValidationError(f"User with email '{normalized_email}' already exists.")

        org_id: str | None = None
        if organization_name:
            slug = organization_name.strip().lower().replace(" ", "-")
            org = db.query(Organization).filter(Organization.slug == slug).first()
            if not org:
                org = Organization(name=organization_name.strip(), slug=slug)
                db.add(org)
                db.flush()
            org_id = org.id

        user = User(
            email=normalized_email,
            full_name=full_name.strip(),
            hashed_password=hash_password(password),
            role=role.value,
            organization_id=org_id,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        token = create_access_token(user.id, role=UserRole(user.role), extra_claims={"email": user.email})
        return user, token

    def authenticate_user(self, db: Session, *, email: str, password: str) -> tuple[User, str]:
        normalized_email = email.strip().lower()
        user = db.query(User).filter(User.email == normalized_email).first()
        if not user or not verify_password(password, user.hashed_password):
            raise SecurityBoundaryError("Invalid email or password.")
        if not user.is_active:
            raise SecurityBoundaryError("User account is inactive.")
        token = create_access_token(user.id, role=UserRole(user.role), extra_claims={"email": user.email})
        return user, token
