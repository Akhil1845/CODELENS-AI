"""User lookup and profile service."""

from __future__ import annotations

from sqlalchemy.orm import Session

from backend.app.models.entities import User
from shared.exceptions import ResourceNotFoundError


class UserService:
    """Provides read/update helpers for central User records."""

    def get_user(self, db: Session, user_id: str) -> User:
        user = db.query(User).filter(User.id == user_id).first()
        if not user:
            raise ResourceNotFoundError(f"User '{user_id}' not found.")
        return user

    def list_users(self, db: Session, limit: int = 50) -> list[User]:
        return db.query(User).order_by(User.created_at.desc()).limit(limit).all()
