"""Public developer webhooks with HMAC-SHA256 signing and delivery/retry logging."""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import secrets
from typing import Any
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.app.audit.service import AuditService
from backend.app.core.config import get_settings
from backend.app.database.session import get_db
from backend.app.dependencies.auth import get_current_user
from backend.app.models.entities import User, WebhookDeliveryRecord, WebhookEndpointRecord
from backend.app.vault.crypto import decrypt_secret, encrypt_secret, mask_secret

router = APIRouter(prefix="/webhooks", tags=["Developer Webhooks"])
_audit = AuditService()


def _validate_public_webhook_url(raw_url: str) -> str:
    parsed = urlparse(raw_url.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Webhook URL must use http or https with a valid hostname.")
    host = parsed.hostname.lower()
    if host in {"localhost", "127.0.0.1", "0.0.0.0", "::1"} or host.endswith(".local"):  # noqa: S104
        raise ValueError("Private or loopback webhook targets are not permitted.")
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            raise ValueError("Private or reserved IP addresses are not permitted.")
    except ValueError as exc:
        if "not permitted" in str(exc):
            raise
    return raw_url.strip()


class WebhookCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    target_url: str = Field(min_length=8, max_length=500)
    events: list[str] = Field(default_factory=lambda: ["project.analyzed", "security.scanned"])
    organization_id: str | None = None


@router.get("", response_model=list[dict])
def list_webhooks(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    rows = (
        db.query(WebhookEndpointRecord)
        .filter(WebhookEndpointRecord.owner_id == current_user.id)
        .order_by(WebhookEndpointRecord.created_at.desc())
        .all()
    )
    return [
        {
            "id": r.id,
            "name": r.name,
            "target_url": r.target_url,
            "events": r.events,
            "masked_secret": r.masked_secret,
            "enabled": r.enabled,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]


@router.post("", response_model=dict, status_code=201)
def create_webhook(
    payload: WebhookCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        safe_url = _validate_public_webhook_url(payload.target_url)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    raw_secret = f"whsec_{secrets.token_hex(24)}"
    enc_secret = encrypt_secret(
        raw_secret,
        master_key=get_settings().vault_master_key,
        aad=f"webhook:{current_user.id}",
    )
    row = WebhookEndpointRecord(
        owner_id=current_user.id,
        organization_id=payload.organization_id,
        name=payload.name.strip(),
        target_url=safe_url,
        events=payload.events,
        encrypted_secret=enc_secret,
        masked_secret=mask_secret(raw_secret),
        enabled=True,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    _audit.record(
        db,
        action="webhook.created",
        resource_type="webhook",
        resource_id=row.id,
        actor_id=current_user.id,
        details={"events": payload.events},
    )
    return {
        "id": row.id,
        "name": row.name,
        "target_url": row.target_url,
        "events": row.events,
        "masked_secret": row.masked_secret,
        "enabled": row.enabled,
    }


@router.post("/{webhook_id}/test", response_model=dict)
async def test_webhook_delivery(
    webhook_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    row = (
        db.query(WebhookEndpointRecord)
        .filter(
            WebhookEndpointRecord.id == webhook_id,
            WebhookEndpointRecord.owner_id == current_user.id,
        )
        .first()
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Webhook not found.")

    secret = decrypt_secret(
        row.encrypted_secret,
        master_key=get_settings().vault_master_key,
        aad=f"webhook:{current_user.id}",
    )
    body = json.dumps({"event": "webhook.ping", "webhook_id": row.id}, separators=(",", ":"))
    sig = "sha256=" + hmac.new(secret.encode("utf-8"), body.encode("utf-8"), hashlib.sha256).hexdigest()

    status_str = "failed"
    code: int | None = None
    attempts = 0
    for _ in range(2):
        attempts += 1
        try:
            async with httpx.AsyncClient(timeout=4.0) as client:
                resp = await client.post(
                    row.target_url,
                    content=body,
                    headers={"Content-Type": "application/json", "X-CodeLens-Signature": sig},
                )
            code = resp.status_code
            if 200 <= resp.status_code < 300:
                status_str = "delivered"
                break
            status_str = f"http_{resp.status_code}"
        except Exception as exc:
            status_str = f"error_{type(exc).__name__}"

    delivery = WebhookDeliveryRecord(
        webhook_id=row.id,
        event_name="webhook.ping",
        attempt_count=attempts,
        status=status_str,
        response_code=code,
        signature_header=sig,
    )
    db.add(delivery)
    db.commit()
    return {
        "delivery_id": delivery.id,
        "status": status_str,
        "attempt_count": attempts,
        "response_code": code,
        "signature_header": sig,
    }


@router.delete("/{webhook_id}", response_model=dict)
def delete_webhook(
    webhook_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    row = (
        db.query(WebhookEndpointRecord)
        .filter(
            WebhookEndpointRecord.id == webhook_id,
            WebhookEndpointRecord.owner_id == current_user.id,
        )
        .first()
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Webhook not found.")
    db.delete(row)
    db.commit()
    return {"deleted": True, "webhook_id": webhook_id}
