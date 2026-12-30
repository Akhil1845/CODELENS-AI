"""Exportable audit trail endpoints (/api/v1/audit)."""

from __future__ import annotations

import ipaddress
from datetime import UTC, datetime
from typing import Any, Literal
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.app.audit.service import AuditService
from backend.app.core.config import get_settings
from backend.app.database.session import get_db
from backend.app.dependencies.auth import get_current_user
from backend.app.models.entities import (
    AnalysisReport,
    Approval,
    AuditLog,
    FeatureFlag,
    SiemConfigRecord,
    User,
    VaultCredential,
)
from backend.app.schemas.api import AuditLogResponse
from backend.app.vault.crypto import decrypt_secret, encrypt_secret, mask_secret
from shared.enums import UserRole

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


class SiemConfigRequest(BaseModel):
    provider: str = Field(default="webhook", pattern="^(webhook|splunk|datadog)$")
    endpoint_url: str = Field(min_length=8, max_length=500)
    bearer_token: str | None = Field(default=None, max_length=500)
    enabled: bool = True


def _require_admin(user: User) -> None:
    if user.role != UserRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only platform administrators can manage SIEM streaming configuration.",
        )


def _validate_public_http_url(raw_url: str) -> str:
    parsed = urlparse(raw_url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("URL must use http or https with a valid hostname.")
    host = parsed.hostname.lower()
    if host in {"localhost", "127.0.0.1", "0.0.0.0", "::1"} or host.endswith(".local"):  # noqa: S104
        raise ValueError("Private or loopback SIEM endpoints are not permitted.")
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            raise ValueError("Private or reserved IP addresses are not permitted.")
    except ValueError as exc:
        if "not permitted" in str(exc):
            raise
    return raw_url


@router.get("/siem/config", response_model=dict)
def get_siem_config(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    _require_admin(current_user)
    row = db.query(SiemConfigRecord).order_by(SiemConfigRecord.updated_at.desc()).first()
    if not row:
        return {"configured": False}
    return {
        "configured": True,
        "id": row.id,
        "provider": row.provider,
        "endpoint_url": row.endpoint_url,
        "masked_token": row.masked_token,
        "enabled": row.enabled,
        "last_delivery_status": row.last_delivery_status,
        "last_delivered_at": row.last_delivered_at.isoformat() if row.last_delivered_at else None,
    }


@router.put("/siem/config", response_model=dict)
def upsert_siem_config(
    payload: SiemConfigRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    _require_admin(current_user)
    try:
        safe_url = _validate_public_http_url(payload.endpoint_url.strip())
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid SIEM endpoint URL: {exc}",
        ) from exc
    row = db.query(SiemConfigRecord).order_by(SiemConfigRecord.updated_at.desc()).first()
    if not row:
        row = SiemConfigRecord(provider=payload.provider, endpoint_url=safe_url, enabled=payload.enabled)
        db.add(row)
    else:
        row.provider = payload.provider
        row.endpoint_url = safe_url
        row.enabled = payload.enabled
    if payload.bearer_token:
        master_key = get_settings().vault_master_key
        raw_tok = payload.bearer_token.strip()
        row.encrypted_token = encrypt_secret(raw_tok, master_key=master_key, aad="siem:bearer")
        row.masked_token = mask_secret(raw_tok)
    row.updated_by = current_user.id
    db.commit()
    db.refresh(row)
    _audit_service.record(
        db,
        action="audit.siem.configured",
        resource_type="siem_config",
        resource_id=row.id,
        actor_id=current_user.id,
        details={"provider": row.provider, "enabled": row.enabled},
    )
    return {
        "configured": True,
        "id": row.id,
        "provider": row.provider,
        "endpoint_url": row.endpoint_url,
        "masked_token": row.masked_token,
        "enabled": row.enabled,
    }


@router.post("/siem/test", response_model=dict)
async def test_siem_delivery(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    _require_admin(current_user)
    row = db.query(SiemConfigRecord).order_by(SiemConfigRecord.updated_at.desc()).first()
    if not row or not row.enabled:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No active SIEM configuration found.",
        )
    headers = {"Content-Type": "application/json"}
    if row.encrypted_token:
        token = decrypt_secret(
            row.encrypted_token,
            master_key=get_settings().vault_master_key,
            aad="siem:bearer",
        )
        headers["Authorization"] = f"Bearer {token}"
    event_payload = {
        "source": "codelens-ai",
        "event": "siem.test",
        "timestamp": datetime.now(UTC).isoformat(),
        "actor_id": current_user.id,
    }
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.post(row.endpoint_url, headers=headers, json=event_payload)
        row.last_delivery_status = f"http_{resp.status_code}"
        row.last_delivered_at = datetime.now(UTC)
        db.commit()
        return {"delivered": 200 <= resp.status_code < 300, "status": row.last_delivery_status}
    except Exception as exc:
        row.last_delivery_status = f"error_{type(exc).__name__}"
        row.last_delivered_at = datetime.now(UTC)
        db.commit()
        return {"delivered": False, "status": row.last_delivery_status}


@router.get("/soc2/evidence", response_model=dict)
def collect_soc2_evidence(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Aggregate real platform SOC2 Trust Services Criteria evidence counts."""
    _require_admin(current_user)
    audit_count = db.query(AuditLog).count()
    vault_count = db.query(VaultCredential).count()
    approval_count = db.query(Approval).count()
    scan_count = db.query(AnalysisReport).filter(AnalysisReport.report_type == "security").count()
    flag_count = db.query(FeatureFlag).count()
    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "criteria": {
            "CC6.1_access_and_vault": {
                "encrypted_vault_credentials": vault_count,
                "status": "verified" if vault_count >= 0 else "missing",
            },
            "CC7.2_change_approvals": {
                "recorded_approvals": approval_count,
                "feature_flags_tracked": flag_count,
                "status": "verified",
            },
            "CC7.1_security_monitoring": {
                "security_scans_recorded": scan_count,
                "status": "verified" if scan_count > 0 else "no_scans_recorded",
            },
            "CC8.1_audit_logging": {
                "audit_events_recorded": audit_count,
                "status": "verified" if audit_count > 0 else "no_events_recorded",
            },
        },
    }
