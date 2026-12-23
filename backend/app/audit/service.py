"""Audit log persistence service."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from backend.app.models.entities import AuditLog


class AuditService:
    """Records immutable audit events in PostgreSQL."""

    def record(
        self,
        db: Session,
        *,
        action: str,
        resource_type: str,
        resource_id: str | None = None,
        project_id: str | None = None,
        actor_id: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> AuditLog:
        entry = AuditLog(
            project_id=project_id,
            actor_id=actor_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            details=details or {},
        )
        db.add(entry)
        db.commit()
        db.refresh(entry)
        return entry
