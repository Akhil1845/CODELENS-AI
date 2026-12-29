"""Secure Credential Vault endpoints (/api/v1/vault)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.app.database.session import get_db
from backend.app.dependencies.auth import get_current_user
from backend.app.models.entities import User
from backend.app.schemas.api import (
    VaultCredentialCreateRequest,
    VaultCredentialResponse,
    VaultCredentialRevokeRequest,
    VaultCredentialRotateRequest,
)
from backend.app.vault.service import VaultService
from backend.app.vault.system_smtp import SystemSmtpService

router = APIRouter(prefix="/vault", tags=["Credential Vault"])
_vault_service = VaultService()
_system_smtp_service = SystemSmtpService()


class SystemSmtpConfigRequest(BaseModel):
    sender_email: str
    app_password: str = Field(min_length=1)
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = Field(default=465, ge=1, le=65535)
    use_ssl: bool = True
    use_starttls: bool = False
    verify_smtp: bool = False
    test_recipient: str | None = None


class SystemSmtpTestRequest(BaseModel):
    test_recipient: str | None = None


@router.get("/system/smtp")
def get_system_smtp_status(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    rec = _system_smtp_service.get_status(db, admin_user=current_user)
    if not rec:
        return {"configured": False, "provider": "gmail", "status": "not_configured"}
    return {
        "configured": True,
        "id": rec.id,
        "provider": rec.provider,
        "sender_email": rec.sender_email,
        "smtp_host": rec.smtp_host,
        "smtp_port": rec.smtp_port,
        "use_ssl": rec.use_ssl,
        "use_starttls": rec.use_starttls,
        "masked_password": rec.masked_password,
        "key_version": rec.key_version,
        "status": rec.status,
        "last_verified_at": rec.last_verified_at,
        "last_rotated_at": rec.last_rotated_at,
    }


@router.put("/system/smtp")
def configure_system_smtp(
    payload: SystemSmtpConfigRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    rec = _system_smtp_service.configure_or_rotate(
        db,
        admin_user=current_user,
        sender_email=payload.sender_email,
        app_password=payload.app_password,
        smtp_host=payload.smtp_host,
        smtp_port=payload.smtp_port,
        use_ssl=payload.use_ssl,
        use_starttls=payload.use_starttls,
        verify_smtp=payload.verify_smtp,
        test_recipient=payload.test_recipient,
    )
    return {
        "configured": True,
        "id": rec.id,
        "provider": rec.provider,
        "sender_email": rec.sender_email,
        "masked_password": rec.masked_password,
        "key_version": rec.key_version,
        "status": rec.status,
        "last_verified_at": rec.last_verified_at,
        "last_rotated_at": rec.last_rotated_at,
    }


@router.post("/system/smtp/test")
def test_system_smtp(
    payload: SystemSmtpTestRequest | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    rec = _system_smtp_service.test_connection(
        db,
        admin_user=current_user,
        test_recipient=payload.test_recipient if payload else None,
    )
    return {
        "verified": True,
        "sender_email": rec.sender_email,
        "last_verified_at": rec.last_verified_at,
    }


@router.post("", response_model=VaultCredentialResponse, status_code=201)
def create_credential(
    payload: VaultCredentialCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> VaultCredentialResponse:
    cred = _vault_service.create_credential(
        db,
        user=current_user,
        name=payload.name,
        credential_type=payload.credential_type,
        secret_value=payload.secret_value,
        provider=payload.provider,
        scope=payload.scope,
        project_id=payload.project_id,
        organization_id=payload.organization_id,
        expires_at=payload.expires_at,
        metadata=payload.metadata,
    )
    return VaultCredentialResponse.model_validate(cred)


@router.get("", response_model=list[VaultCredentialResponse])
def list_credentials(
    scope: str | None = Query(default=None),
    credential_type: str | None = Query(default=None),
    project_id: str | None = Query(default=None),
    status: str | None = Query(default=None),
    expiring_within_days: int | None = Query(default=None, ge=1, le=365),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[VaultCredentialResponse]:
    creds = _vault_service.list_credentials(
        db,
        user=current_user,
        scope=scope,
        credential_type=credential_type,
        project_id=project_id,
        status=status,
        expiring_within_days=expiring_within_days,
    )
    return [VaultCredentialResponse.model_validate(item) for item in creds]


@router.get("/{credential_id}", response_model=VaultCredentialResponse)
def get_credential(
    credential_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> VaultCredentialResponse:
    cred = _vault_service.get_credential(db, credential_id=credential_id, user=current_user)
    return VaultCredentialResponse.model_validate(cred)


@router.post("/{credential_id}/rotate", response_model=VaultCredentialResponse)
def rotate_credential(
    credential_id: str,
    payload: VaultCredentialRotateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> VaultCredentialResponse:
    cred = _vault_service.rotate_credential(
        db,
        credential_id=credential_id,
        user=current_user,
        new_secret_value=payload.secret_value,
        expires_at=payload.expires_at,
    )
    return VaultCredentialResponse.model_validate(cred)


@router.post("/{credential_id}/revoke", response_model=VaultCredentialResponse)
def revoke_credential(
    credential_id: str,
    payload: VaultCredentialRevokeRequest | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> VaultCredentialResponse:
    cred = _vault_service.revoke_credential(
        db,
        credential_id=credential_id,
        user=current_user,
        reason=payload.reason if payload else None,
    )
    return VaultCredentialResponse.model_validate(cred)


@router.post("/{credential_id}/test")
def test_credential(
    credential_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    return _vault_service.test_credential(db, credential_id=credential_id, user=current_user)


@router.delete("/{credential_id}", status_code=204)
def delete_credential(
    credential_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Response:
    _vault_service.delete_credential(db, credential_id=credential_id, user=current_user)
    return Response(status_code=204)
