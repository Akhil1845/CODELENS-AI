"""Centralized Human Approval Gate endpoints (/api/v1/approvals)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from backend.app.approvals.service import ApprovalService
from backend.app.database.session import get_db
from backend.app.dependencies.auth import get_current_user
from backend.app.models.entities import User
from backend.app.schemas.api import (
    ApprovalCreateRequest,
    ApprovalDecisionRequest,
    ApprovalResponse,
)

router = APIRouter(prefix="/approvals", tags=["Human Approval Gates"])
_approval_service = ApprovalService()


@router.post("", response_model=ApprovalResponse, status_code=201)
def request_approval(
    payload: ApprovalCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ApprovalResponse:
    approval = _approval_service.request_approval(
        db,
        user=current_user,
        project_id=payload.project_id,
        action_type=payload.action_type,
        resource_id=payload.resource_id,
        details=payload.details,
        expires_in_minutes=payload.expires_in_minutes,
    )
    return ApprovalResponse.model_validate(approval)


@router.get("", response_model=list[ApprovalResponse])
def list_approvals(
    project_id: str | None = Query(default=None),
    status: str | None = Query(default=None),
    action_type: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[ApprovalResponse]:
    rows = _approval_service.list_approvals(
        db,
        user=current_user,
        project_id=project_id,
        status=status,
        action_type=action_type,
        limit=limit,
    )
    return [ApprovalResponse.model_validate(row) for row in rows]


@router.get("/{approval_id}", response_model=ApprovalResponse)
def get_approval(
    approval_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ApprovalResponse:
    approval = _approval_service.get_approval(db, approval_id=approval_id, user=current_user)
    return ApprovalResponse.model_validate(approval)


@router.post("/{approval_id}/approve", response_model=ApprovalResponse)
def approve_gate(
    approval_id: str,
    payload: ApprovalDecisionRequest | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ApprovalResponse:
    approval = _approval_service.decide_approval(
        db,
        approval_id=approval_id,
        user=current_user,
        approve=True,
        reason=payload.reason if payload else None,
    )
    return ApprovalResponse.model_validate(approval)


@router.post("/{approval_id}/reject", response_model=ApprovalResponse)
def reject_gate(
    approval_id: str,
    payload: ApprovalDecisionRequest | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ApprovalResponse:
    approval = _approval_service.decide_approval(
        db,
        approval_id=approval_id,
        user=current_user,
        approve=False,
        reason=payload.reason if payload else None,
    )
    return ApprovalResponse.model_validate(approval)
