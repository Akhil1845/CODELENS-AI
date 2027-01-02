"""Phase 3 tests: AES-256-GCM versioning, System Gmail SMTP isolation, rotation, and redaction."""

from __future__ import annotations

import smtplib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from backend.app.auth.email import send_password_reset_email
from backend.app.core.config import get_settings
from backend.app.core.redaction import redact_secrets
from backend.app.core.storage import FileStorageService
from backend.app.database.session import Base, create_db_engine, get_db, get_session_factory
from backend.app.dependencies.services import get_import_manager, get_project_service
from backend.app.main import create_app
from backend.app.models.entities import SystemSmtpCredential, User, VaultCredential
from backend.app.projects.service import ProjectService
from backend.app.repository.service import RepositoryImportManager
from backend.app.vault.crypto import decrypt_with_key_ring, encrypt_secret
from backend.app.vault.service import VaultService
from shared.enums import UserRole
from shared.exceptions import ProviderUnavailableError, SecurityBoundaryError


def _build_client(tmp_path: Path) -> tuple[TestClient, object]:
    engine = create_db_engine(f"sqlite:///{tmp_path / 'phase3_vault.sqlite'}")
    Base.metadata.create_all(bind=engine)
    session_factory = get_session_factory(engine)
    storage = FileStorageService(storage_root=tmp_path / "storage")
    app = create_app()

    def override_db():
        db: Session = session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_project_service] = lambda: ProjectService(storage)
    app.dependency_overrides[get_import_manager] = lambda: RepositoryImportManager(
        storage=storage, project_service=ProjectService(storage)
    )
    return TestClient(app), session_factory


def test_aes_gcm_unique_nonce_tamper_rejection_and_key_ring() -> None:
    key_v1 = "master-key-version-1-at-least-32-chars!"
    key_v2 = "master-key-version-2-at-least-32-chars!"
    c1 = encrypt_secret("my-secret-value", master_key=key_v1, aad="cred-1:1")
    c2 = encrypt_secret("my-secret-value", master_key=key_v1, aad="cred-1:1")
    assert c1 != c2  # Unique random nonce per encryption

    # Tampered tag/ciphertext rejected
    tampered = c1[:-2] + ("AA" if c1[-2:] != "AA" else "BB")
    with pytest.raises(SecurityBoundaryError):
        decrypt_with_key_ring(
            tampered,
            key_version=1,
            active_version=1,
            active_master_key=key_v1,
            aad="cred-1:1",
        )

    # Wrong key rejected
    with pytest.raises(SecurityBoundaryError):
        decrypt_with_key_ring(
            c1,
            key_version=1,
            active_version=1,
            active_master_key=key_v2,
            aad="cred-1:1",
        )

    # Key-ring decrypts v1 record when active key is v2
    plain = decrypt_with_key_ring(
        c1,
        key_version=1,
        active_version=2,
        active_master_key=key_v2,
        previous_keys={1: key_v1},
        aad="cred-1:1",
    )
    assert plain == "my-secret-value"


def test_system_smtp_isolation_failed_rotation_and_db_email_delivery(
    tmp_path: Path, monkeypatch
) -> None:
    client, session_factory = _build_client(tmp_path)
    with client:
        # Register ordinary developer and promote a second user to admin
        dev = client.post(
            "/api/v1/auth/register",
            json={
                "email": "dev-vault@codelens.local",
                "full_name": "Dev Vault",
                "password": "StrongPassword123!",
            },
        ).json()
        dev_headers = {"Authorization": f"Bearer {dev['access_token']}"}

        admin = client.post(
            "/api/v1/auth/register",
            json={
                "email": "admin-vault@codelens.local",
                "full_name": "Admin Vault",
                "password": "StrongPassword123!",
            },
        ).json()
        admin_id = admin["user"]["id"]
        admin_headers = {"Authorization": f"Bearer {admin['access_token']}"}

        db: Session = session_factory()
        try:
            admin_user = db.query(User).filter(User.id == admin_id).first()
            assert admin_user is not None
            admin_user.role = UserRole.ADMIN.value
            db.commit()
        finally:
            db.close()

        client.cookies.clear()

        # Ordinary developer and organization owner cannot access or configure system Gmail SMTP (403)
        assert client.get("/api/v1/vault/system/smtp", headers=dev_headers).status_code == 403
        assert (
            client.put(
                "/api/v1/vault/system/smtp",
                json={"sender_email": "proj@gmail.com", "app_password": "abcd efgh ijkl mnop"},
                headers=dev_headers,
            ).status_code
            == 403
        )
        owner = client.post(
            "/api/v1/auth/register",
            json={
                "email": "org-owner-vault@codelens.local",
                "full_name": "Org Owner",
                "password": "StrongPassword123!",
                "organization_name": "Vault Test Org",
            },
        ).json()
        owner_headers = {"Authorization": f"Bearer {owner['access_token']}"}
        client.cookies.clear()
        assert client.get("/api/v1/vault/system/smtp", headers=owner_headers).status_code == 403

        # Admin configures encrypted Gmail SMTP credential
        put_res = client.put(
            "/api/v1/vault/system/smtp",
            json={
                "sender_email": "codelens.projects@gmail.com",
                "app_password": "initial-gmail-app-pass",
                "verify_smtp": False,
            },
            headers=admin_headers,
        )
        assert put_res.status_code == 200
        body = put_res.json()
        assert body["configured"] is True
        assert body["sender_email"] == "codelens.projects@gmail.com"
        assert "initial-gmail-app-pass" not in str(body)

        # Failed replacement with verify_smtp=True preserves old active credential
        def _fail_smtp(*args, **kwargs):
            raise smtplib.SMTPAuthenticationError(535, b"Invalid credentials")

        monkeypatch.setattr(smtplib, "SMTP_SSL", _fail_smtp)
        bad_rot = client.put(
            "/api/v1/vault/system/smtp",
            json={
                "sender_email": "codelens.projects@gmail.com",
                "app_password": "bad-replacement-pass",
                "verify_smtp": True,
            },
            headers=admin_headers,
        )
        assert bad_rot.status_code == 503

        # Verify DB still holds the original encrypted credential and send_password_reset_email uses it
        sent: list[tuple[str, str, str]] = []

        class _FakeSmtpSsl:
            def __init__(self, host: str, port: int, **_kwargs) -> None:
                self.host = host
                self.port = port

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def login(self, user: str, password: str) -> None:
                sent.append(("login", user, password))

            def send_message(self, msg) -> None:
                sent.append(("send", msg["To"], msg["Subject"]))

        monkeypatch.setattr(smtplib, "SMTP_SSL", _FakeSmtpSsl)
        db = session_factory()
        try:
            send_password_reset_email("user@example.com", "https://app.local/reset?token=t1", db=db)
        finally:
            db.close()

        assert sent[0] == ("login", "codelens.projects@gmail.com", "initial-gmail-app-pass")
        assert sent[1][0] == "send"
        assert sent[1][1] == "user@example.com"


def test_user_vault_isolation_test_endpoint_and_master_key_rotation(tmp_path: Path) -> None:
    client, session_factory = _build_client(tmp_path)
    with client:
        u1 = client.post(
            "/api/v1/auth/register",
            json={
                "email": "u1@codelens.local",
                "full_name": "User One",
                "password": "StrongPassword123!",
            },
        ).json()
        u1_headers = {"Authorization": f"Bearer {u1['access_token']}"}

        u2 = client.post(
            "/api/v1/auth/register",
            json={
                "email": "u2@codelens.local",
                "full_name": "User Two",
                "password": "StrongPassword123!",
            },
        ).json()
        u2_headers = {"Authorization": f"Bearer {u2['access_token']}"}
        client.cookies.clear()

        created = client.post(
            "/api/v1/vault",
            json={
                "name": "OpenAI Key",
                "credential_type": "llm_api_key",
                "provider": "openai",
                "secret_value": "sk-test-1234567890abcdef",
            },
            headers=u1_headers,
        )
        assert created.status_code == 201
        cred_id = created.json()["id"]
        assert "sk-test-1234567890abcdef" not in str(created.json())

        # User 2 cannot read, test, rotate, or delete User 1's credential
        assert client.get(f"/api/v1/vault/{cred_id}", headers=u2_headers).status_code == 404
        assert client.post(f"/api/v1/vault/{cred_id}/test", headers=u2_headers).status_code == 404
        assert client.delete(f"/api/v1/vault/{cred_id}", headers=u2_headers).status_code == 404

        # User 1 can test their credential internally without plaintext exposure
        tested = client.post(f"/api/v1/vault/{cred_id}/test", headers=u1_headers)
        assert tested.status_code == 200
        assert tested.json()["verified"] is True
        assert "sk-test-1234567890abcdef" not in str(tested.json())

        # Master key rotation re-encrypts DB records to v2
        db: Session = session_factory()
        try:
            u1_obj = db.query(User).filter(User.id == u1["user"]["id"]).first()
            assert u1_obj is not None
            u1_obj.role = UserRole.ADMIN.value
            db.add(
                SystemSmtpCredential(
                    provider="gmail",
                    sender_email="rot@gmail.com",
                    encrypted_password=encrypt_secret(
                        "smtp-pass-123",
                        master_key=get_settings().vault_master_key,
                        aad="system_smtp:rot-id:1",
                    ),
                    id="rot-id",
                    masked_password="smtp****123",  # noqa: S106
                    secret_fingerprint="fp",  # noqa: S106
                    key_version=1,
                    status="active",
                )
            )
            db.commit()
            new_master = "rotated-master-key-v2-at-least-32-chars!"
            counts = VaultService().rotate_master_key(
                db, admin_user=u1_obj, new_master_key=new_master, new_version=2
            )
            assert counts["vault_records"] >= 1
            assert counts["smtp_records"] == 1
            rec = db.query(VaultCredential).filter(VaultCredential.id == cred_id).first()
            assert rec is not None and rec.key_version == 2
        finally:
            db.close()


def test_secret_redaction_strips_sensitive_values() -> None:
    sample = (
        "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.payload.sig "
        "key=sk-1234567890abcdef1234 db=postgresql://codelens:mysecret@localhost:5433/codelens "
        "codelens_access_token=jwt_cookie_val ghp_1234567890abcdefghij"
    )
    redacted = redact_secrets(sample)
    assert "eyJhbGciOiJIUzI1NiJ9" not in redacted
    assert "sk-1234567890abcdef1234" not in redacted
    assert "mysecret" not in redacted
    assert "jwt_cookie_val" not in redacted
    assert "ghp_1234567890abcdefghij" not in redacted
    assert isinstance(ProviderUnavailableError("test"), Exception)
