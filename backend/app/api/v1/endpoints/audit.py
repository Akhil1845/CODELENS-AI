"""Exportable audit trail endpoints (/api/v1/audit)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from backend.app.audit.service import AuditService
from backend.app.database.session import get_db
from backend.app.dependencies.auth import get_current_user
from backend.app.models.entities import User
from backend.app.schemas.api import AuditLogResponse

router = APIRouter(prefix="/audit", tags=["Audit & Governance"])
_audit_service = AuditService()


@router.get("", response_model=list[AuditLogResponse])
def list_audit_logs(
    project_id: str | None = Query(default=None),
    actor_id: str | None = Query(default=None),
    action: str | None = Query(default=None),
    resource_type: str | None = Query(default=None),
    start_date: datetime | None = Query(default=None),
    end_date: datetime | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[AuditLogResponse]:
    logs = _audit_service.query_logs(
        db,
        user=current_user,
        project_id=project_id,
        actor_id=actor_id,
        action=action,
        resource_type=resource_type,
        start_date=start_date,
        end_date=end_date,
        limit=limit,
        offset=offset,
    )
    return [AuditLogResponse.model_validate(item) for item in logs]


@router.get("/export")
def export_audit_logs(
    format: Literal["json", "csv"] = Query(default="json"),
    project_id: str | None = Query(default=None),
    actor_id: str | None = Query(default=None),
    action: str | None = Query(default=None),
    resource_type: str | None = Query(default=None),
    start_date: datetime | None = Query(default=None),
    end_date: datetime | None = Query(default=None),
    limit: int = Query(default=1000, ge=1, le=10000),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Response:
    logs = _audit_service.query_logs(
        db,
        user=current_user,
        project_id=project_id,
        actor_id=actor_id,
        action=action,
        resource_type=resource_type,
        start_date=start_date,
        end_date=end_date,
        limit=limit,
        offset=0,
    )
    if format == "csv":
        content = _audit_service.export_csv(logs)
        return Response(
            content=content,
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="audit_logs.csv"'},
        )
    content = _audit_service.export_json(logs)
    return Response(
        content=content,
        media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="audit_logs.json"'},
    )
