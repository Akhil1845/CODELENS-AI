"""Per-user and per-project usage quota management and enforcement."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from backend.app.audit.service import AuditService
from backend.app.dependencies.auth import get_accessible_project
from backend.app.models.entities import UsageQuota, User
from shared.exceptions import ResourceNotFoundError, ValidationError

DEFAULT_USER_QUOTAS: dict[str, tuple[int, int | None]] = {
    "api_requests": (10_000, 86_400),
    "agent_runs": (200, 86_400),
    "storage_bytes": (500 * 1024 * 1024, None),
    "vault_credentials": (50, None),
}

DEFAULT_PROJECT_QUOTAS: dict[str, tuple[int, int | None]] = {
    "api_requests": (50_000, 86_400),
    "agent_runs": (500, 86_400),
    "storage_bytes": (1024 * 1024 * 1024, None),
    "vault_credentials": (100, None),
}


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


class QuotaService:
    """Manages per-user and per-project usage quotas."""

    def __init__(self, audit_service: AuditService | None = None) -> None:
        self._audit = audit_service or AuditService()

    @staticmethod
    def _defaults_for(scope: str) -> dict[str, tuple[int, int | None]]:
        if scope == "user":
            return DEFAULT_USER_QUOTAS
        if scope == "project":
            return DEFAULT_PROJECT_QUOTAS
        raise ValidationError(f"Unsupported quota scope '{scope}'.")

    def _sync_window(self, db: Session, quota: UsageQuota) -> UsageQuota:
        reset_at = _ensure_utc(quota.reset_at)
        if quota.window_seconds and reset_at is not None and reset_at <= _utc_now():
            quota.used_value = 0
            quota.reset_at = _utc_now() + timedelta(seconds=quota.window_seconds)
            db.commit()
            db.refresh(quota)
        return quota

    def get_or_create_quota(
        self,
        db: Session,
        *,
        scope: str,
        metric: str,
        user_id: str | None = None,
        project_id: str | None = None,
    ) -> UsageQuota:
        defaults = self._defaults_for(scope)
        if metric not in defaults:
            raise ValidationError(f"Unsupported quota metric '{metric}'.")

        query = db.query(UsageQuota).filter(
            UsageQuota.scope == scope,
            UsageQuota.metric == metric,
        )
        if scope == "user":
            if not user_id:
                raise ValidationError("user_id is required for user-scoped quota.")
            query = query.filter(UsageQuota.user_id == user_id, UsageQuota.project_id.is_(None))
        else:
            if not project_id:
                raise ValidationError("project_id is required for project-scoped quota.")
            query = query.filter(UsageQuota.project_id == project_id, UsageQuota.user_id.is_(None))

        quota = query.first()
        if quota:
            return self._sync_window(db, quota)

        default_limit, default_window = defaults[metric]
        quota = UsageQuota(
            scope=scope,
            user_id=user_id if scope == "user" else None,
            project_id=project_id if scope == "project" else None,
            metric=metric,
            limit_value=default_limit,
            used_value=0,
            window_seconds=default_window,
            reset_at=(_utc_now() + timedelta(seconds=default_window)) if default_window else None,
        )
        db.add(quota)
        db.commit()
        db.refresh(quota)
        return quota

    def list_user_quotas(self, db: Session, *, user_id: str) -> list[UsageQuota]:
        return [
            self.get_or_create_quota(db, scope="user", metric=metric, user_id=user_id)
            for metric in DEFAULT_USER_QUOTAS
        ]

    def list_project_quotas(self, db: Session, *, project_id: str, user: User) -> list[UsageQuota]:
        project = get_accessible_project(db, project_id, user)
        return [
            self.get_or_create_quota(db, scope="project", metric=metric, project_id=project.id)
            for metric in DEFAULT_PROJECT_QUOTAS
        ]

    def set_quota(
        self,
        db: Session,
        *,
        scope: str,
        target_id: str,
        metric: str,
        limit_value: int,
        window_seconds: int | None,
        actor: User,
    ) -> UsageQuota:
        if scope == "user":
            target_user = db.query(User).filter(User.id == target_id).first()
            if not target_user:
                raise ResourceNotFoundError("User not found.")
            quota = self.get_or_create_quota(db, scope="user", metric=metric, user_id=target_id)
            project_id = None
        elif scope == "project":
            project = get_accessible_project(db, target_id, actor, require_manage=True)
            quota = self.get_or_create_quota(
                db, scope="project", metric=metric, project_id=project.id
            )
            project_id = project.id
        else:
            raise ValidationError(f"Unsupported quota scope '{scope}'.")

        quota.limit_value = limit_value
        if window_seconds is not None:
            quota.window_seconds = window_seconds
            quota.reset_at = _utc_now() + timedelta(seconds=window_seconds)
        db.commit()
        db.refresh(quota)

        self._audit.record(
            db,
            action="quota.updated",
            resource_type="usage_quota",
            resource_id=quota.id,
            project_id=project_id,
            actor_id=actor.id,
            details={
                "scope": scope,
                "target_id": target_id,
                "metric": metric,
                "limit_value": limit_value,
            },
        )
        return quota

    def consume_quota(
        self,
        db: Session,
        *,
        scope: str,
        metric: str,
        user_id: str | None = None,
        project_id: str | None = None,
        amount: int = 1,
    ) -> UsageQuota:
        quota = self.get_or_create_quota(
            db,
            scope=scope,
            metric=metric,
            user_id=user_id,
            project_id=project_id,
        )
        if quota.used_value + amount > quota.limit_value:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"{scope.capitalize()} quota exceeded for '{metric}' ({quota.used_value}/{quota.limit_value}).",
            )
        quota.used_value += amount
        db.commit()
        db.refresh(quota)
        return quota
