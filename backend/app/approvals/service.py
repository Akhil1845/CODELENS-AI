"""Centralized Human Approval Gate service for sensitive platform actions."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from backend.app.audit.service import AuditService
from backend.app.dependencies.auth import get_accessible_project, list_accessible_projects
from backend.app.models.entities import Approval, User
from shared.enums import ApprovalStatus, UserRole
from shared.exceptions import ApprovalRequiredError, ResourceNotFoundError, ValidationError

VALID_APPROVAL_ACTION_TYPES = frozenset(
    {
        "destructive_action",
        "db_schema_change",
        "git_push",
        "git_merge",
        "production_deployment",
        "sensitive_mcp_tool",
    }
)


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


class ApprovalService:
    """Manages human-in-the-loop approval gates and enforcement."""

    def __init__(self, audit_service: AuditService | None = None) -> None:
        self._audit = audit_service or AuditService()

    @staticmethod
    def _sync_expiration(db: Session, approval: Approval) -> Approval:
        expires_at = _ensure_utc(approval.expires_at)
        if (
            approval.status == ApprovalStatus.PENDING.value
            and expires_at is not None
            and expires_at <= _utc_now()
        ):
            approval.status = ApprovalStatus.EXPIRED.value
            db.commit()
            db.refresh(approval)
        return approval

    def request_approval(
        self,
        db: Session,
        *,
        user: User,
        project_id: str,
        action_type: str,
        resource_id: str | None = None,
        details: dict[str, Any] | None = None,
        expires_in_minutes: int | None = 60,
    ) -> Approval:
        if action_type not in VALID_APPROVAL_ACTION_TYPES:
            raise ValidationError(
                f"Unsupported approval action_type '{action_type}'. "
                f"Allowed: {sorted(VALID_APPROVAL_ACTION_TYPES)}"
            )
        project = get_accessible_project(db, project_id, user, require_write=True)
        expires_at = (
            _utc_now() + timedelta(minutes=expires_in_minutes)
            if expires_in_minutes is not None
            else None
        )
        approval = Approval(
            project_id=project.id,
            action_type=action_type,
            status=ApprovalStatus.PENDING.value,
            requested_by=user.id,
            resource_id=resource_id,
            details=details or {},
            expires_at=expires_at,
        )
        db.add(approval)
        db.commit()
        db.refresh(approval)

        self._audit.record(
            db,
            action="approval.requested",
            resource_type="approval",
            resource_id=approval.id,
            project_id=project.id,
            actor_id=user.id,
            details={
                "action_type": action_type,
                "target_resource_id": resource_id,
            },
        )
        return approval

    def list_approvals(
        self,
        db: Session,
        *,
        user: User,
        project_id: str | None = None,
        status: str | None = None,
        action_type: str | None = None,
        limit: int = 100,
    ) -> list[Approval]:
        query = db.query(Approval)
        if project_id:
            project = get_accessible_project(db, project_id, user)
            query = query.filter(Approval.project_id == project.id)
        elif user.role != UserRole.ADMIN.value:
            accessible_ids = [p.id for p in list_accessible_projects(db, user, limit=500)]
            if not accessible_ids:
                return []
            query = query.filter(Approval.project_id.in_(accessible_ids))

        if action_type:
            query = query.filter(Approval.action_type == action_type)

        rows = query.order_by(Approval.created_at.desc()).limit(limit).all()
        synced = [self._sync_expiration(db, item) for item in rows]
        if status:
            synced = [item for item in synced if item.status == status]
        return synced

    def get_approval(self, db: Session, *, approval_id: str, user: User) -> Approval:
        approval = db.query(Approval).filter(Approval.id == approval_id).first()
        if not approval:
            raise ResourceNotFoundError("Approval record not found.")
        get_accessible_project(db, approval.project_id, user)
        return self._sync_expiration(db, approval)

    def decide_approval(
        self,
        db: Session,
        *,
        approval_id: str,
        user: User,
        approve: bool,
        reason: str | None = None,
    ) -> Approval:
        approval = db.query(Approval).filter(Approval.id == approval_id).first()
        if not approval:
            raise ResourceNotFoundError("Approval record not found.")

        get_accessible_project(db, approval.project_id, user, require_manage=True)
        approval = self._sync_expiration(db, approval)
        if approval.status != ApprovalStatus.PENDING.value:
            raise ValidationError(
                f"Approval is already '{approval.status}' and cannot be decided again."
            )

        approval.status = (
            ApprovalStatus.APPROVED.value if approve else ApprovalStatus.REJECTED.value
        )
        approval.approved_by = user.id
        approval.decision_reason = reason
        approval.decided_at = _utc_now()
        db.commit()
        db.refresh(approval)

        self._audit.record(
            db,
            action="approval.approved" if approve else "approval.rejected",
            resource_type="approval",
            resource_id=approval.id,
            project_id=approval.project_id,
            actor_id=user.id,
            details={
                "action_type": approval.action_type,
                "reason": reason,
            },
        )
        return approval

    def assert_approved(
        self,
        db: Session,
        *,
        approval_id: str | None,
        project_id: str,
        action_type: str,
    ) -> Approval:
        """Enforce that a valid, unexpired, approved gate exists for the sensitive action."""
        if not approval_id:
            raise ApprovalRequiredError(
                f"Human approval is required before executing '{action_type}'."
            )
        approval = db.query(Approval).filter(Approval.id == approval_id).first()
        if not approval or approval.project_id != project_id or approval.action_type != action_type:
            raise ApprovalRequiredError(
                f"Valid approval for '{action_type}' on this project is required."
            )
        approval = self._sync_expiration(db, approval)
        if approval.status != ApprovalStatus.APPROVED.value:
            raise ApprovalRequiredError(
                f"Approval '{approval_id}' is '{approval.status}', not approved."
            )
        return approval
