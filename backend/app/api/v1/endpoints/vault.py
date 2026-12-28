"""Secure Credential Vault endpoints (/api/v1/vault)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Response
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

router = APIRouter(prefix="/vault", tags=["Credential Vault"])
_vault_service = VaultService()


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


@router.delete("/{credential_id}", status_code=204)
def delete_credential(
    credential_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Response:
    _vault_service.delete_credential(db, credential_id=credential_id, user=current_user)
    return Response(status_code=204)
