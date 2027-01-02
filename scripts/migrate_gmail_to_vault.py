"""Safe 8-step migration of Gmail SMTP credentials from .env into encrypted PostgreSQL.

Follows the safe migration sequence:
1. Inspect .env / Settings without printing secret values.
2. Validate MAIL_USERNAME and MAIL_PASSWORD availability.
3. Encrypt MAIL_PASSWORD with AES-256-GCM and store in system_smtp_credentials.
4. Verify decryption matches original without printing plaintext.
5. (Optional --verify-smtp) Test live Gmail SMTP authentication.
6. (Optional --test-recipient) Send a controlled verification email.
7. (Manual / E2E) Verify Forgot Password workflow.
8. (Optional --finalize, ONLY after --verify-smtp succeeds) Remove MAIL_PASSWORD from .env.
"""

from __future__ import annotations

import argparse
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.core.config import get_settings  # noqa: E402
from backend.app.database.session import get_session_factory  # noqa: E402
from backend.app.models.entities import SystemSmtpCredential  # noqa: E402
from backend.app.vault.crypto import (  # noqa: E402
    decrypt_with_key_ring,
    encrypt_secret,
    fingerprint_secret,
    mask_secret,
)
from backend.app.vault.system_smtp import _smtp_auth_and_optional_send  # noqa: E402


def _remove_mail_password_from_env(env_path: Path) -> None:
    if not env_path.exists():
        return
    lines = env_path.read_text(encoding="utf-8").splitlines()
    updated = [
        "MAIL_PASSWORD=" if line.strip().startswith("MAIL_PASSWORD=") else line
        for line in lines
    ]
    env_path.write_text("\n".join(updated) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Migrate Gmail SMTP credentials to encrypted PostgreSQL.")
    parser.add_argument("--verify-smtp", action="store_true", help="Run live Gmail SMTP authentication test.")
    parser.add_argument("--test-recipient", help="Optional recipient for controlled SMTP delivery test.")
    parser.add_argument(
        "--finalize",
        action="store_true",
        help="Clear MAIL_PASSWORD from .env after live SMTP verification succeeds.",
    )
    parser.add_argument("--env-file", default=".env", help="Path to .env file.")
    args = parser.parse_args()

    settings = get_settings()
    if not settings.mail_username or not settings.mail_password:
        print("Step 1-2 FAILED: MAIL_USERNAME or MAIL_PASSWORD is not configured.")
        return 1
    print(f"Step 1-2 OK: Found Gmail sender '{settings.mail_username}' (password redacted).")

    db = get_session_factory()()
    try:
        existing = (
            db.query(SystemSmtpCredential)
            .filter(SystemSmtpCredential.provider == "gmail")
            .first()
        )
        record_id = existing.id if existing else str(uuid.uuid4())
        key_ver = settings.vault_master_key_version
        aad = f"system_smtp:{record_id}:{key_ver}"
        encrypted = encrypt_secret(
            settings.mail_password,
            master_key=settings.vault_master_key,
            aad=aad,
        )
        decrypted = decrypt_with_key_ring(
            encrypted,
            key_version=key_ver,
            active_version=key_ver,
            active_master_key=settings.vault_master_key,
            previous_keys=settings.vault_previous_master_keys,
            aad=aad,
        )
        if decrypted != settings.mail_password:
            print("Step 4 FAILED: Decryption verification mismatch.")
            return 1
        print("Step 3-4 OK: Encrypted Gmail App Password and verified decryption.")

        if args.verify_smtp:
            _smtp_auth_and_optional_send(
                host=settings.mail_host,
                port=settings.mail_port,
                username=settings.mail_username,
                password=decrypted,
                sender=settings.mail_from or settings.mail_username,
                use_ssl=settings.mail_use_ssl,
                use_starttls=settings.mail_use_starttls,
                timeout_seconds=settings.mail_timeout_seconds,
                test_recipient=args.test_recipient,
            )
            print("Step 5-6 OK: Live Gmail SMTP authentication" + (
                f" and delivery to {args.test_recipient}" if args.test_recipient else ""
            ) + " succeeded.")

        if existing:
            existing.sender_email = settings.mail_username.strip().lower()
            existing.encrypted_password = encrypted
            existing.masked_password = mask_secret(settings.mail_password)
            existing.secret_fingerprint = fingerprint_secret(settings.mail_password)
            existing.key_version = key_ver
            existing.status = "active"
        else:
            db.add(
                SystemSmtpCredential(
                    id=record_id,
                    provider="gmail",
                    sender_email=settings.mail_username.strip().lower(),
                    smtp_host=settings.mail_host,
                    smtp_port=settings.mail_port,
                    use_ssl=settings.mail_use_ssl,
                    use_starttls=settings.mail_use_starttls,
                    encrypted_password=encrypted,
                    masked_password=mask_secret(settings.mail_password),
                    secret_fingerprint=fingerprint_secret(settings.mail_password),
                    key_version=key_ver,
                    status="active",
                )
            )
        db.commit()
        print("Persisted encrypted Gmail credential to PostgreSQL (system_smtp_credentials).")

        if args.finalize:
            if not args.verify_smtp:
                print("Step 8 REFUSED: Pass --verify-smtp before --finalize so rollback is preserved.")
                return 1
            _remove_mail_password_from_env(Path(args.env_file))
            print("Step 8 OK: Cleared MAIL_PASSWORD from .env after verified SMTP check.")
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
