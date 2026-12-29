"""System-owned encrypted Gmail SMTP credential management and safe rotation."""

from __future__ import annotations

import smtplib
import ssl
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import formataddr

from sqlalchemy.orm import Session

from backend.app.audit.service import AuditService
from backend.app.core.config import get_settings
from backend.app.core.redaction import redact_secrets
from backend.app.models.entities import SystemSmtpCredential, User
from backend.app.vault.crypto import (
    decrypt_with_key_ring,
    encrypt_secret,
    fingerprint_secret,
    mask_secret,
)
from shared.enums import UserRole
from shared.exceptions import ProviderUnavailableError, SecurityBoundaryError, ValidationError

_ADMIN_ROLES = frozenset({UserRole.ADMIN.value})


@dataclass(slots=True)
class RuntimeSmtpConfig:
    """In-memory SMTP settings resolved from encrypted PostgreSQL storage or env fallback."""

    host: str
    port: int
    username: str
    password: str
    sender: str
    use_ssl: bool
    use_starttls: bool
    timeout_seconds: int
    source: str  # "database_vault" | "environment_fallback"


def _smtp_auth_and_optional_send(
    *,
    host: str,
    port: int,
    username: str,
    password: str,
    sender: str,
    use_ssl: bool,
    use_starttls: bool,
    timeout_seconds: int,
    test_recipient: str | None = None,
) -> None:
    if not use_ssl and not use_starttls:
        raise ValidationError("SMTP must use SSL or STARTTLS.")

    context = ssl.create_default_context()
    try:
        if use_ssl:
            with smtplib.SMTP_SSL(host, port, timeout=timeout_seconds, context=context) as server:
                server.login(username, password)
                if test_recipient:
                    msg = EmailMessage()
                    msg["Subject"] = "CodeLens AI — SMTP Verification"
                    msg["From"] = sender if "<" in sender else formataddr(("CODELENS_AI", sender))
                    msg["To"] = test_recipient
                    msg.set_content("CodeLens AI encrypted Gmail SMTP verification succeeded.")
                    server.send_message(msg)
            return

        with smtplib.SMTP(host, port, timeout=timeout_seconds) as server:
            server.ehlo()
            server.starttls(context=context)
            server.ehlo()
            server.login(username, password)
            if test_recipient:
                msg = EmailMessage()
                msg["Subject"] = "CodeLens AI — SMTP Verification"
                msg["From"] = sender if "<" in sender else formataddr(("CODELENS_AI", sender))
                msg["To"] = test_recipient
                msg.set_content("CodeLens AI encrypted Gmail SMTP verification succeeded.")
                server.send_message(msg)
    except (smtplib.SMTPException, OSError) as exc:
        raise ProviderUnavailableError(
            f"SMTP verification failed: {redact_secrets(type(exc).__name__)}"
        ) from exc


class SystemSmtpService:
    """Manages the isolated system-owned Gmail SMTP credential in PostgreSQL."""

    def __init__(self, audit_service: AuditService | None = None) -> None:
        self._audit = audit_service or AuditService()

    @staticmethod
    def _require_admin(user: User) -> None:
        if user.role not in _ADMIN_ROLES:
            raise SecurityBoundaryError(
                "Only administrators may access or manage system SMTP credentials."
            )

    def get_status(self, db: Session, *, admin_user: User) -> SystemSmtpCredential | None:
        self._require_admin(admin_user)
        return (
            db.query(SystemSmtpCredential)
            .filter(SystemSmtpCredential.provider == "gmail")
            .order_by(SystemSmtpCredential.updated_at.desc())
            .first()
        )

    def configure_or_rotate(
        self,
        db: Session,
        *,
        admin_user: User,
        sender_email: str,
        app_password: str,
        smtp_host: str = "smtp.gmail.com",
        smtp_port: int = 465,
        use_ssl: bool = True,
        use_starttls: bool = False,
        verify_smtp: bool = False,
        test_recipient: str | None = None,
    ) -> SystemSmtpCredential:
        self._require_admin(admin_user)
        clean_email = sender_email.strip().lower()
        clean_password = app_password.strip()
        if not clean_email or "@" not in clean_email:
            raise ValidationError("A valid Gmail sender email is required.")
        if not clean_password:
            raise ValidationError("Gmail App Password cannot be empty.")

        if verify_smtp:
            _smtp_auth_and_optional_send(
                host=smtp_host,
                port=smtp_port,
                username=clean_email,
                password=clean_password,
                sender=clean_email,
                use_ssl=use_ssl,
                use_starttls=use_starttls,
                timeout_seconds=get_settings().mail_timeout_seconds,
                test_recipient=test_recipient,
            )

        settings = get_settings()
        active_version = settings.vault_master_key_version
        existing = (
            db.query(SystemSmtpCredential)
            .filter(SystemSmtpCredential.provider == "gmail")
            .first()
        )
        record_id = existing.id if existing else str(uuid.uuid4())
        aad = f"system_smtp:{record_id}:{active_version}"
        encrypted = encrypt_secret(clean_password, master_key=settings.vault_master_key, aad=aad)

        # Verify decryption matches before committing
        decrypted_check = decrypt_with_key_ring(
            encrypted,
            key_version=active_version,
            active_version=active_version,
            active_master_key=settings.vault_master_key,
            previous_keys=settings.vault_previous_master_keys,
            aad=aad,
        )
        if decrypted_check != clean_password:
            raise SecurityBoundaryError("System SMTP encryption self-check failed.")

        now = datetime.now(UTC)
        if existing:
            existing.sender_email = clean_email
            existing.smtp_host = smtp_host
            existing.smtp_port = smtp_port
            existing.use_ssl = use_ssl
            existing.use_starttls = use_starttls
            existing.encrypted_password = encrypted
            existing.masked_password = mask_secret(clean_password)
            existing.secret_fingerprint = fingerprint_secret(clean_password)
            existing.key_version = active_version
            existing.status = "active"
            existing.last_rotated_at = now
            existing.updated_by = admin_user.id
            if verify_smtp:
                existing.last_verified_at = now
            record = existing
            action = "system.smtp.rotated"
        else:
            record = SystemSmtpCredential(
                id=record_id,
                provider="gmail",
                sender_email=clean_email,
                smtp_host=smtp_host,
                smtp_port=smtp_port,
                use_ssl=use_ssl,
                use_starttls=use_starttls,
                encrypted_password=encrypted,
                masked_password=mask_secret(clean_password),
                secret_fingerprint=fingerprint_secret(clean_password),
                key_version=active_version,
                status="active",
                last_verified_at=now if verify_smtp else None,
                updated_by=admin_user.id,
            )
            db.add(record)
            action = "system.smtp.configured"

        db.commit()
        db.refresh(record)
        self._audit.record(
            db,
            action=action,
            resource_type="system_smtp_credential",
            resource_id=record.id,
            actor_id=admin_user.id,
            details={
                "provider": "gmail",
                "sender_email": clean_email,
                "key_version": record.key_version,
                "verified_smtp": verify_smtp,
            },
        )
        return record

    def test_connection(
        self,
        db: Session,
        *,
        admin_user: User,
        test_recipient: str | None = None,
    ) -> SystemSmtpCredential:
        self._require_admin(admin_user)
        record = (
            db.query(SystemSmtpCredential)
            .filter(
                SystemSmtpCredential.provider == "gmail",
                SystemSmtpCredential.status == "active",
            )
            .first()
        )
        if not record:
            raise ProviderUnavailableError("No active encrypted system Gmail credential found.")

        settings = get_settings()
        aad = f"system_smtp:{record.id}:{record.key_version}"
        password = decrypt_with_key_ring(
            record.encrypted_password,
            key_version=record.key_version,
            active_version=settings.vault_master_key_version,
            active_master_key=settings.vault_master_key,
            previous_keys=settings.vault_previous_master_keys,
            aad=aad,
        )
        try:
            _smtp_auth_and_optional_send(
                host=record.smtp_host,
                port=record.smtp_port,
                username=record.sender_email,
                password=password,
                sender=record.sender_email,
                use_ssl=record.use_ssl,
                use_starttls=record.use_starttls,
                timeout_seconds=settings.mail_timeout_seconds,
                test_recipient=test_recipient,
            )
        finally:
            password = ""

        record.last_verified_at = datetime.now(UTC)
        db.commit()
        db.refresh(record)
        self._audit.record(
            db,
            action="system.smtp.tested",
            resource_type="system_smtp_credential",
            resource_id=record.id,
            actor_id=admin_user.id,
            details={"test_recipient": bool(test_recipient), "verified": True},
        )
        return record

    def resolve_runtime_smtp_config(
        self, db: Session | None, *, settings=None
    ) -> RuntimeSmtpConfig:
        """Internal backend-only resolver for password reset & system email delivery."""
        settings = settings or get_settings()
        if db is not None:
            record = (
                db.query(SystemSmtpCredential)
                .filter(
                    SystemSmtpCredential.provider == "gmail",
                    SystemSmtpCredential.status == "active",
                )
                .first()
            )
            if record:
                aad = f"system_smtp:{record.id}:{record.key_version}"
                password = decrypt_with_key_ring(
                    record.encrypted_password,
                    key_version=record.key_version,
                    active_version=settings.vault_master_key_version,
                    active_master_key=settings.vault_master_key,
                    previous_keys=settings.vault_previous_master_keys,
                    aad=aad,
                )
                return RuntimeSmtpConfig(
                    host=record.smtp_host,
                    port=record.smtp_port,
                    username=record.sender_email,
                    password=password,
                    sender=record.sender_email,
                    use_ssl=record.use_ssl,
                    use_starttls=record.use_starttls,
                    timeout_seconds=settings.mail_timeout_seconds,
                    source="database_vault",
                )

        if not settings.mail_enabled:
            raise ProviderUnavailableError("Password reset email is not enabled.")
        required_settings = (
            settings.mail_host,
            settings.mail_username,
            settings.mail_password,
            settings.mail_from,
        )
        if not all(required_settings):
            raise ProviderUnavailableError("Password reset email is not fully configured.")
        return RuntimeSmtpConfig(
            host=settings.mail_host,
            port=settings.mail_port,
            username=settings.mail_username,
            password=settings.mail_password,
            sender=settings.mail_from,
            use_ssl=settings.mail_use_ssl,
            use_starttls=settings.mail_use_starttls,
            timeout_seconds=settings.mail_timeout_seconds,
            source="environment_fallback",
        )
