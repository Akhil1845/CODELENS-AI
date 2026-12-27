"""Per-user and per-project usage quota endpoints (/api/v1/quotas)."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.app.database.session import get_db
from backend.app.dependencies.auth import get_current_user, require_roles
from backend.app.models.entities import UsageQuota, User
from backend.app.quotas.service import QuotaService
from backend.app.schemas.api import QuotaResponse, QuotaUpsertRequest
from shared.enums import UserRole

router = APIRouter(prefix="/quotas", tags=["Usage Quotas"])
_quota_service = QuotaService()


def _to_response(quota: UsageQuota) -> QuotaResponse:
    return QuotaResponse(
        id=quota.id,
        scope=quota.scope,
        user_id=quota.user_id,
        project_id=quota.project_id,
        metric=quota.metric,
        limit_value=quota.limit_value,
        used_value=quota.used_value,
        remaining_value=max(0, quota.limit_value - quota.used_value),
        window_seconds=quota.window_seconds,
        reset_at=quota.reset_at,
        created_at=quota.created_at,
        updated_at=quota.updated_at,
    )


@router.get("/me", response_model=list[QuotaResponse])
def get_my_quotas(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[QuotaResponse]:
    quotas = _quota_service.list_user_quotas(db, user_id=current_user.id)
    return [_to_response(q) for q in quotas]


@router.get("/projects/{project_id}", response_model=list[QuotaResponse])
def get_project_quotas(
    project_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[QuotaResponse]:
    quotas = _quota_service.list_project_quotas(db, project_id=project_id, user=current_user)
    return [_to_response(q) for q in quotas]


@router.put("/users/{user_id}", response_model=QuotaResponse)
def update_user_quota(
    user_id: str,
    payload: QuotaUpsertRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.ADMIN)),
) -> QuotaResponse:
    quota = _quota_service.set_quota(
        db,
        scope="user",
        target_id=user_id,
        metric=payload.metric,
        limit_value=payload.limit_value,
        window_seconds=payload.window_seconds,
        actor=current_user,
    )
    return _to_response(quota)


@router.put("/projects/{project_id}", response_model=QuotaResponse)
def update_project_quota(
    project_id: str,
    payload: QuotaUpsertRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> QuotaResponse:
    quota = _quota_service.set_quota(
        db,
        scope="project",
        target_id=project_id,
        metric=payload.metric,
        limit_value=payload.limit_value,
        window_seconds=payload.window_seconds,
        actor=current_user,
    )
    return _to_response(quota)
