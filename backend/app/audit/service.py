"""Audit log persistence, querying, and export service."""

from __future__ import annotations

import csv
import io
import json
from datetime import datetime
from typing import Any

from sqlalchemy import or_
from sqlalchemy.orm import Session

from backend.app.dependencies.auth import get_accessible_project
from backend.app.models.entities import AuditLog, User
from shared.enums import UserRole


class AuditService:
    """Records immutable audit events in PostgreSQL and supports filtered export."""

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

    def query_logs(
        self,
        db: Session,
        *,
        user: User,
        project_id: str | None = None,
        actor_id: str | None = None,
        action: str | None = None,
        resource_type: str | None = None,
        start_date: datetime | None = None,
        end_date: datetime | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[AuditLog]:
        query = db.query(AuditLog)
        if project_id:
            project = get_accessible_project(db, project_id, user)
            query = query.filter(AuditLog.project_id == project.id)
        elif user.role != UserRole.ADMIN.value:
            from backend.app.models.entities import (
                OrganizationMembership,
                Project,
                ProjectMember,
            )

            membership_clauses = [
                Project.owner_id == user.id,
                Project.id.in_(
                    db.query(ProjectMember.project_id).filter(ProjectMember.user_id == user.id)
                ),
                Project.id.in_(
                    db.query(Project.id)
                    .join(
                        OrganizationMembership,
                        Project.organization_id == OrganizationMembership.organization_id,
                    )
                    .filter(OrganizationMembership.user_id == user.id)
                ),
            ]
            if user.organization_id:
                membership_clauses.append(Project.organization_id == user.organization_id)
            accessible_project_subquery = db.query(Project.id).filter(or_(*membership_clauses))
            query = query.filter(
                or_(
                    AuditLog.project_id.in_(accessible_project_subquery),
                    AuditLog.actor_id == user.id,
                )
            )

        if actor_id:
            query = query.filter(AuditLog.actor_id == actor_id)
        if action:
            query = query.filter(AuditLog.action == action)
        if resource_type:
            query = query.filter(AuditLog.resource_type == resource_type)
        if start_date:
            query = query.filter(AuditLog.created_at >= start_date)
        if end_date:
            query = query.filter(AuditLog.created_at <= end_date)

        return (
            query.order_by(AuditLog.created_at.desc())
            .offset(offset)
            .limit(limit)
            .all()
        )

    @staticmethod
    def export_csv(logs: list[AuditLog]) -> str:
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(
            [
                "id",
                "created_at",
                "project_id",
                "actor_id",
                "action",
                "resource_type",
                "resource_id",
                "details",
            ]
        )
        def _sanitize_csv_cell(value: object) -> str:
            text = "" if value is None else str(value)
            if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
                return "'" + text
            return text

        for entry in logs:
            writer.writerow(
                [
                    _sanitize_csv_cell(entry.id),
                    _sanitize_csv_cell(entry.created_at.isoformat() if entry.created_at else ""),
                    _sanitize_csv_cell(entry.project_id or ""),
                    _sanitize_csv_cell(entry.actor_id or ""),
                    _sanitize_csv_cell(entry.action),
                    _sanitize_csv_cell(entry.resource_type),
                    _sanitize_csv_cell(entry.resource_id or ""),
                    _sanitize_csv_cell(json.dumps(entry.details or {}, sort_keys=True)),
                ]
            )
        return buffer.getvalue()

    @staticmethod
    def export_json(logs: list[AuditLog]) -> str:
        payload = [
            {
                "id": entry.id,
                "created_at": entry.created_at.isoformat() if entry.created_at else None,
                "project_id": entry.project_id,
                "actor_id": entry.actor_id,
                "action": entry.action,
                "resource_type": entry.resource_type,
                "resource_id": entry.resource_id,
                "details": entry.details or {},
            }
            for entry in logs
        ]
        return json.dumps(payload, indent=2)
