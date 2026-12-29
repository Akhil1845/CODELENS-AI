"""Secure Credential Vault domain service with RBAC, rotation, revocation, and audit."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import or_
from sqlalchemy.orm import Session

from backend.app.audit.service import AuditService
from backend.app.core.config import get_settings
from backend.app.dependencies.auth import get_accessible_organization, get_accessible_project
from backend.app.models.entities import ProjectMember, SystemSmtpCredential, User, VaultCredential
from backend.app.quotas.service import QuotaService
from backend.app.vault.crypto import (
    decrypt_with_key_ring,
    encrypt_secret,
    fingerprint_secret,
    mask_secret,
)
from shared.enums import UserRole
from shared.exceptions import ResourceNotFoundError, SecurityBoundaryError, ValidationError

VALID_CREDENTIAL_TYPES = frozenset(
    {
        "llm_api_key",
        "github_token",
        "oauth_credential",
        "cloud_credential",
        "db_credential",
        "mcp_token",
        "generic_secret",
    }
)
VALID_SCOPES = frozenset({"user", "project", "organization"})
_MANAGER_ROLES = frozenset({UserRole.ADMIN.value, UserRole.OWNER.value, UserRole.MAINTAINER.value})


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


class VaultService:
    """Manages encrypted credentials at rest with strict RBAC and audit logging."""

    def __init__(
        self,
        audit_service: AuditService | None = None,
        quota_service: QuotaService | None = None,
    ) -> None:
        self._audit = audit_service or AuditService()
        self._quotas = quota_service or QuotaService(self._audit)

    @staticmethod
    def _assert_not_viewer(user: User) -> None:
        if user.role == UserRole.VIEWER.value:
            raise SecurityBoundaryError("Viewers are not permitted to access the credential vault.")

    @staticmethod
    def _sync_expiration(db: Session, cred: VaultCredential) -> VaultCredential:
        expires_at = _ensure_utc(cred.expires_at)
        if cred.status == "active" and expires_at is not None and expires_at <= _utc_now():
            cred.status = "expired"
            db.commit()
            db.refresh(cred)
        return cred

    def _assert_access(
        self,
        db: Session,
        cred: VaultCredential,
        user: User,
        *,
        require_manage: bool = False,
    ) -> None:
        self._assert_not_viewer(user)
        if user.role == UserRole.ADMIN.value:
            return

        if cred.scope == "user":
            if cred.owner_id != user.id:
                raise ResourceNotFoundError("Vault credential not found.")
            return

        if cred.scope == "project":
            if not cred.project_id:
                raise ResourceNotFoundError("Vault credential not found.")
            is_owner = cred.owner_id == user.id
            get_accessible_project(
                db,
                cred.project_id,
                user,
                require_write=True,
                require_manage=require_manage and not is_owner,
            )
            return

        if cred.scope == "organization":
            if not cred.organization_id:
                raise ResourceNotFoundError("Vault credential not found.")
            is_owner = cred.owner_id == user.id
            get_accessible_organization(
                db,
                cred.organization_id,
                user,
                require_manage=require_manage and not is_owner,
            )
            return

        raise ResourceNotFoundError("Vault credential not found.")

    def create_credential(
        self,
        db: Session,
        *,
        user: User,
        name: str,
        credential_type: str,
        secret_value: str,
        provider: str | None = None,
        scope: str = "user",
        project_id: str | None = None,
        organization_id: str | None = None,
        expires_at: datetime | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> VaultCredential:
        self._assert_not_viewer(user)
        if credential_type not in VALID_CREDENTIAL_TYPES:
            raise ValidationError(
                f"Unsupported credential_type '{credential_type}'. "
                f"Allowed: {sorted(VALID_CREDENTIAL_TYPES)}"
            )
        if scope not in VALID_SCOPES:
            raise ValidationError(f"Unsupported scope '{scope}'. Allowed: {sorted(VALID_SCOPES)}")

        normalized_expires = _ensure_utc(expires_at)
        if normalized_expires is not None and normalized_expires <= _utc_now():
            raise ValidationError("Credential expiration timestamp must be in the future.")

        resolved_org_id = organization_id
        resolved_project_id = project_id

        if scope == "project":
            if not project_id:
                raise ValidationError("project_id is required for project-scoped credentials.")
            project = get_accessible_project(db, project_id, user, require_write=True)
            resolved_project_id = project.id
            resolved_org_id = project.organization_id
        elif scope == "organization":
            target_org = organization_id or user.organization_id
            if not target_org:
                raise ValidationError(
                    "organization_id is required for organization-scoped credentials."
                )
            org = get_accessible_organization(db, target_org, user, require_manage=True)
            resolved_org_id = org.id
            resolved_project_id = None
        else:
            resolved_project_id = None
            resolved_org_id = user.organization_id

        self._quotas.consume_quota(
            db,
            scope="user",
            metric="vault_credentials",
            user_id=user.id,
        )
        if resolved_project_id:
            self._quotas.consume_quota(
                db,
                scope="project",
                metric="vault_credentials",
                project_id=resolved_project_id,
            )

        cred_id = uuid.uuid4().hex
        key_version = 1
        master_key = get_settings().vault_master_key
        encrypted = encrypt_secret(
            secret_value,
            master_key=master_key,
            aad=f"{cred_id}:{key_version}",
        )

        cred = VaultCredential(
            id=cred_id,
            name=name.strip(),
            credential_type=credential_type,
            provider=provider.strip().lower() if provider else None,
            scope=scope,
            owner_id=user.id,
            organization_id=resolved_org_id,
            project_id=resolved_project_id,
            encrypted_value=encrypted,
            masked_value=mask_secret(secret_value),
            secret_fingerprint=fingerprint_secret(secret_value),
            key_version=key_version,
            status="active",
            expires_at=normalized_expires,
            metadata_json=metadata or {},
        )
        db.add(cred)
        db.commit()
        db.refresh(cred)

        self._audit.record(
            db,
            action="vault.credential.created",
            resource_type="vault_credential",
            resource_id=cred.id,
            project_id=cred.project_id,
            actor_id=user.id,
            details={
                "name": cred.name,
                "credential_type": cred.credential_type,
                "provider": cred.provider,
                "scope": cred.scope,
                "masked_value": cred.masked_value,
            },
        )
        return cred

    def list_credentials(
        self,
        db: Session,
        *,
        user: User,
        scope: str | None = None,
        credential_type: str | None = None,
        project_id: str | None = None,
        status: str | None = None,
        expiring_within_days: int | None = None,
    ) -> list[VaultCredential]:
        self._assert_not_viewer(user)
        query = db.query(VaultCredential)

        if project_id:
            project = get_accessible_project(db, project_id, user, require_write=True)
            query = query.filter(VaultCredential.project_id == project.id)
        elif user.role != UserRole.ADMIN.value:
            accessible_project_ids = db.query(ProjectMember.project_id).filter(
                ProjectMember.user_id == user.id,
                ProjectMember.role != UserRole.VIEWER.value,
            )
            clauses = [
                VaultCredential.owner_id == user.id,
                VaultCredential.project_id.in_(accessible_project_ids),
            ]
            if user.organization_id and user.role in _MANAGER_ROLES:
                clauses.append(
                    (VaultCredential.scope == "organization")
                    & (VaultCredential.organization_id == user.organization_id)
                )
            query = query.filter(or_(*clauses))

        if scope:
            query = query.filter(VaultCredential.scope == scope)
        if credential_type:
            query = query.filter(VaultCredential.credential_type == credential_type)

        creds = query.order_by(VaultCredential.created_at.desc()).all()
        synced = [self._sync_expiration(db, item) for item in creds]

        if status:
            synced = [item for item in synced if item.status == status]
        if expiring_within_days is not None:
            cutoff = _utc_now() + timedelta(days=expiring_within_days)
            synced = [
                item
                for item in synced
                if item.expires_at is not None
                and _ensure_utc(item.expires_at) <= cutoff
                and item.status == "active"
            ]
        return synced

    def get_credential(self, db: Session, *, credential_id: str, user: User) -> VaultCredential:
        cred = db.query(VaultCredential).filter(VaultCredential.id == credential_id).first()
        if not cred:
            raise ResourceNotFoundError("Vault credential not found.")
        self._assert_access(db, cred, user, require_manage=False)
        cred = self._sync_expiration(db, cred)
        self._audit.record(
            db,
            action="vault.credential.accessed",
            resource_type="vault_credential",
            resource_id=cred.id,
            project_id=cred.project_id,
            actor_id=user.id,
            details={"credential_type": cred.credential_type, "status": cred.status},
        )
        return cred

    def rotate_credential(
        self,
        db: Session,
        *,
        credential_id: str,
        user: User,
        new_secret_value: str,
        expires_at: datetime | None = None,
    ) -> VaultCredential:
        cred = db.query(VaultCredential).filter(VaultCredential.id == credential_id).first()
        if not cred:
            raise ResourceNotFoundError("Vault credential not found.")
        self._assert_access(db, cred, user, require_manage=True)
        if cred.status == "revoked":
            raise ValidationError("Revoked credentials cannot be rotated; create a new one.")

        normalized_expires = _ensure_utc(expires_at)
        if normalized_expires is not None and normalized_expires <= _utc_now():
            raise ValidationError("Credential expiration timestamp must be in the future.")

        new_version = cred.key_version + 1
        master_key = get_settings().vault_master_key
        cred.encrypted_value = encrypt_secret(
            new_secret_value,
            master_key=master_key,
            aad=f"{cred.id}:{new_version}",
        )
        cred.masked_value = mask_secret(new_secret_value)
        cred.secret_fingerprint = fingerprint_secret(new_secret_value)
        cred.key_version = new_version
        cred.last_rotated_at = _utc_now()
        cred.status = "active"
        if expires_at is not None:
            cred.expires_at = normalized_expires

        db.commit()
        db.refresh(cred)

        self._audit.record(
            db,
            action="vault.credential.rotated",
            resource_type="vault_credential",
            resource_id=cred.id,
            project_id=cred.project_id,
            actor_id=user.id,
            details={
                "key_version": cred.key_version,
                "masked_value": cred.masked_value,
            },
        )
        return cred

    def revoke_credential(
        self,
        db: Session,
        *,
        credential_id: str,
        user: User,
        reason: str | None = None,
    ) -> VaultCredential:
        cred = db.query(VaultCredential).filter(VaultCredential.id == credential_id).first()
        if not cred:
            raise ResourceNotFoundError("Vault credential not found.")
        self._assert_access(db, cred, user, require_manage=True)

        if cred.status != "revoked":
            cred.status = "revoked"
            cred.revoked_at = _utc_now()
            cred.revoked_by = user.id
            cred.encrypted_value = "REVOKED"
            db.commit()
            db.refresh(cred)

            self._audit.record(
                db,
                action="vault.credential.revoked",
                resource_type="vault_credential",
                resource_id=cred.id,
                project_id=cred.project_id,
                actor_id=user.id,
                details={"reason": reason or "revoked_by_user"},
            )
        return cred

    def delete_credential(self, db: Session, *, credential_id: str, user: User) -> None:
        cred = db.query(VaultCredential).filter(VaultCredential.id == credential_id).first()
        if not cred:
            raise ResourceNotFoundError("Vault credential not found.")
        self._assert_access(db, cred, user, require_manage=True)
        project_id = cred.project_id
        cred_type = cred.credential_type
        db.delete(cred)
        db.commit()
        self._audit.record(
            db,
            action="vault.credential.deleted",
            resource_type="vault_credential",
            resource_id=credential_id,
            project_id=project_id,
            actor_id=user.id,
            details={"credential_type": cred_type},
        )

    def resolve_secret_for_internal_use(
        self,
        db: Session,
        *,
        credential_id: str,
        user: User,
    ) -> str:
        """Decrypt a credential strictly for internal backend service execution."""
        cred = db.query(VaultCredential).filter(VaultCredential.id == credential_id).first()
        if not cred:
            raise ResourceNotFoundError("Vault credential not found.")
        self._assert_access(db, cred, user, require_manage=False)
        cred = self._sync_expiration(db, cred)
        if cred.status != "active":
            raise SecurityBoundaryError(f"Vault credential is {cred.status} and cannot be used.")

        settings = get_settings()
        plaintext = decrypt_with_key_ring(
            cred.encrypted_value,
            key_version=cred.key_version,
            active_version=settings.vault_master_key_version,
            active_master_key=settings.vault_master_key,
            previous_keys=settings.vault_previous_master_keys,
            aad=f"{cred.id}:{cred.key_version}",
        )
        cred.last_used_at = _utc_now()
        db.commit()
        self._audit.record(
            db,
            action="vault.credential.used",
            resource_type="vault_credential",
            resource_id=cred.id,
            project_id=cred.project_id,
            actor_id=user.id,
            details={"credential_type": cred.credential_type, "provider": cred.provider},
        )
        return plaintext

    def test_credential(
        self,
        db: Session,
        *,
        credential_id: str,
        user: User,
    ) -> dict[str, Any]:
        """Decrypt and validate a stored credential internally without returning plaintext."""
        plaintext = self.resolve_secret_for_internal_use(
            db, credential_id=credential_id, user=user
        )
        try:
            valid = bool(plaintext and len(plaintext.strip()) >= 8)
            cred = db.query(VaultCredential).filter(VaultCredential.id == credential_id).first()
            return {
                "id": credential_id,
                "status": cred.status if cred else "active",
                "verified": valid,
                "masked_value": cred.masked_value if cred else "****",
                "message": "Decryption and format check succeeded." if valid else "Secret is too short.",
            }
        finally:
            plaintext = ""

    def rotate_master_key(
        self,
        db: Session,
        *,
        admin_user: User,
        new_master_key: str,
        new_version: int,
    ) -> dict[str, int]:
        """Re-encrypt all active vault & system SMTP records to a new master key version."""
        if admin_user.role != UserRole.ADMIN.value:
            raise SecurityBoundaryError("Only platform administrators may rotate the vault master key.")
        if len(new_master_key) < 32:
            raise ValidationError("New master key must be at least 32 characters.")

        settings = get_settings()
        active_creds = db.query(VaultCredential).filter(VaultCredential.status != "revoked").all()
        smtp_creds = db.query(SystemSmtpCredential).filter(SystemSmtpCredential.status == "active").all()

        reencrypted_vault = 0
        for cred in active_creds:
            old_aad = f"{cred.id}:{cred.key_version}"
            plain = decrypt_with_key_ring(
                cred.encrypted_value,
                key_version=cred.key_version,
                active_version=settings.vault_master_key_version,
                active_master_key=settings.vault_master_key,
                previous_keys=settings.vault_previous_master_keys,
                aad=old_aad,
            )
            new_aad = f"{cred.id}:{new_version}"
            new_enc = encrypt_secret(plain, master_key=new_master_key, aad=new_aad)
            if decrypt_with_key_ring(
                new_enc,
                key_version=new_version,
                active_version=new_version,
                active_master_key=new_master_key,
                aad=new_aad,
            ) != plain:
                raise SecurityBoundaryError(f"Verification failed during rotation of {cred.id}.")
            cred.encrypted_value = new_enc
            cred.key_version = new_version
            reencrypted_vault += 1

        reencrypted_smtp = 0
        for smtp_rec in smtp_creds:
            old_aad = f"system_smtp:{smtp_rec.id}:{smtp_rec.key_version}"
            plain = decrypt_with_key_ring(
                smtp_rec.encrypted_password,
                key_version=smtp_rec.key_version,
                active_version=settings.vault_master_key_version,
                active_master_key=settings.vault_master_key,
                previous_keys=settings.vault_previous_master_keys,
                aad=old_aad,
            )
            new_aad = f"system_smtp:{smtp_rec.id}:{new_version}"
            new_enc = encrypt_secret(plain, master_key=new_master_key, aad=new_aad)
            if decrypt_with_key_ring(
                new_enc,
                key_version=new_version,
                active_version=new_version,
                active_master_key=new_master_key,
                aad=new_aad,
            ) != plain:
                raise SecurityBoundaryError(f"Verification failed during rotation of {smtp_rec.id}.")
            smtp_rec.encrypted_password = new_enc
            smtp_rec.key_version = new_version
            reencrypted_smtp += 1

        db.commit()
        self._audit.record(
            db,
            action="vault.master_key.rotated",
            resource_type="vault_master_key",
            resource_id=f"v{new_version}",
            actor_id=admin_user.id,
            details={"vault_records": reencrypted_vault, "smtp_records": reencrypted_smtp},
        )
        return {"vault_records": reencrypted_vault, "smtp_records": reencrypted_smtp}
