"""Tests for Credential Vault, Human Approval Gates, Audit Export, Quotas, and Auth Rate Limiting."""

from __future__ import annotations

import csv
import io
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from backend.app.approvals.service import ApprovalService
from backend.app.core.config import Settings, get_settings
from backend.app.core.rate_limit import reset_in_memory_rate_limits
from backend.app.core.storage import FileStorageService
from backend.app.database.session import Base, create_db_engine, get_db, get_session_factory
from backend.app.dependencies.services import get_import_manager, get_project_service
from backend.app.main import create_app
from backend.app.models.entities import AuditLog, ProjectMember, User, VaultCredential
from backend.app.projects.service import ProjectService
from backend.app.repository.service import RepositoryImportManager
from backend.app.vault.crypto import decrypt_secret
from backend.app.vault.service import VaultService
from shared.exceptions import ApprovalRequiredError, SecurityBoundaryError


@pytest.fixture(autouse=True)
def _clean_rate_limits():
    reset_in_memory_rate_limits()
    yield
    reset_in_memory_rate_limits()


def _build_client(tmp_path: Path):
    db_file = tmp_path / "platform_governance.sqlite"
    engine = create_db_engine(f"sqlite:///{db_file}")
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


def _register_and_auth(
    client: TestClient,
    session_factory,
    *,
    email: str,
    full_name: str = "Test User",
    role: str | None = None,
) -> tuple[str, str]:
    resp = client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "full_name": full_name,
            "password": "StrongPassword123!",
        },
    )
    assert resp.status_code == 201, resp.text
    data = resp.json()
    user_id = data["user"]["id"]
    token = data["access_token"]
    if role:
        with session_factory() as db:
            user = db.query(User).filter(User.id == user_id).first()
            assert user is not None
            user.role = role
            db.commit()
    return user_id, token


def _create_project(client: TestClient, token: str, name: str = "Gov Project") -> str:
    resp = client.post(
        "/api/v1/projects",
        headers={"Authorization": f"Bearer {token}"},
        json={"name": name, "source_type": "local_directory"},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def test_production_settings_require_separate_vault_master_key() -> None:
    with pytest.raises(ValueError, match="VAULT_MASTER_KEY"):
        Settings(app_env="production", secret_key="a" * 40, vault_master_key="")

    with pytest.raises(ValueError, match="distinct from SECRET_KEY"):
        Settings(app_env="production", secret_key="a" * 40, vault_master_key="a" * 40)

    valid = Settings(app_env="production", secret_key="a" * 40, vault_master_key="b" * 40)
    assert valid.vault_master_key != valid.secret_key


def test_vault_lifecycle_encryption_rbac_rotation_revocation_and_expiration(
    tmp_path: Path,
) -> None:
    client, session_factory = _build_client(tmp_path)
    with client:
        owner_id, owner_token = _register_and_auth(
            client, session_factory, email="vault-owner@codelens.local"
        )
        _other_id, other_token = _register_and_auth(
            client, session_factory, email="vault-other@codelens.local"
        )
        _viewer_id, viewer_token = _register_and_auth(
            client, session_factory, email="vault-viewer@codelens.local", role="viewer"
        )
        project_id = _create_project(client, owner_token, name="Vault Proj")

        plaintext_secret = "sk-proj-super-secret-value-1234567890"  # noqa: S105
        create_resp = client.post(
            "/api/v1/vault",
            headers={"Authorization": f"Bearer {owner_token}"},
            json={
                "name": "OpenAI Key",
                "credential_type": "llm_api_key",
                "provider": "openai",
                "scope": "project",
                "project_id": project_id,
                "secret_value": plaintext_secret,
                "expires_at": (datetime.now(UTC) + timedelta(days=5)).isoformat(),
            },
        )
        assert create_resp.status_code == 201, create_resp.text
        created = create_resp.json()
        cred_id = created["id"]
        assert created["masked_value"].startswith("sk-p")
        assert created["masked_value"].endswith("7890")
        assert plaintext_secret not in create_resp.text
        assert created["status"] == "active"
        assert created["key_version"] == 1

        # Verify encrypted at rest and never plaintext in DB or AuditLog
        with session_factory() as db:
            row = db.query(VaultCredential).filter(VaultCredential.id == cred_id).first()
            assert row is not None
            assert row.encrypted_value.startswith("v1:")
            assert plaintext_secret not in row.encrypted_value
            decrypted = decrypt_secret(
                row.encrypted_value,
                master_key=get_settings().vault_master_key,
                aad=f"{cred_id}:1",
            )
            assert decrypted == plaintext_secret
            with pytest.raises(SecurityBoundaryError):
                decrypt_secret(row.encrypted_value, master_key="wrong-key", aad=f"{cred_id}:1")

            audits = db.query(AuditLog).filter(AuditLog.resource_id == cred_id).all()
            assert len(audits) == 1
            assert plaintext_secret not in str(audits[0].details)

        # RBAC: viewer forbidden, unrelated user cannot see project secret
        assert (
            client.get(
                "/api/v1/vault",
                headers={"Authorization": f"Bearer {viewer_token}"},
            ).status_code
            == 403
        )
        assert (
            client.get(
                f"/api/v1/vault/{cred_id}",
                headers={"Authorization": f"Bearer {other_token}"},
            ).status_code
            == 404
        )

        # List with expiring_within_days filter
        list_resp = client.get(
            "/api/v1/vault?expiring_within_days=7",
            headers={"Authorization": f"Bearer {owner_token}"},
        )
        assert list_resp.status_code == 200
        assert len(list_resp.json()) == 1

        # Get single
        get_resp = client.get(
            f"/api/v1/vault/{cred_id}",
            headers={"Authorization": f"Bearer {owner_token}"},
        )
        assert get_resp.status_code == 200
        assert plaintext_secret not in get_resp.text

        # Rotate
        rotated_secret = "sk-proj-rotated-secret-value-9999"  # noqa: S105
        rot_resp = client.post(
            f"/api/v1/vault/{cred_id}/rotate",
            headers={"Authorization": f"Bearer {owner_token}"},
            json={"secret_value": rotated_secret},
        )
        assert rot_resp.status_code == 200, rot_resp.text
        assert rot_resp.json()["key_version"] == 2
        assert rot_resp.json()["masked_value"].endswith("9999")
        assert rotated_secret not in rot_resp.text

        # Internal resolution works while active
        with session_factory() as db:
            owner_user = db.query(User).filter(User.id == owner_id).first()
            assert owner_user is not None
            resolved = VaultService().resolve_secret_for_internal_use(
                db, credential_id=cred_id, user=owner_user
            )
            assert resolved == rotated_secret

        # Expiration tracking
        with session_factory() as db:
            row = db.query(VaultCredential).filter(VaultCredential.id == cred_id).first()
            assert row is not None
            row.expires_at = datetime.now(UTC) - timedelta(minutes=1)
            db.commit()
        exp_resp = client.get(
            f"/api/v1/vault/{cred_id}",
            headers={"Authorization": f"Bearer {owner_token}"},
        )
        assert exp_resp.status_code == 200
        assert exp_resp.json()["status"] == "expired"

        # Revoke
        rev_resp = client.post(
            f"/api/v1/vault/{cred_id}/revoke",
            headers={"Authorization": f"Bearer {owner_token}"},
            json={"reason": "compromised"},
        )
        assert rev_resp.status_code == 200
        assert rev_resp.json()["status"] == "revoked"

        # Cannot rotate after revocation
        rot_after_rev = client.post(
            f"/api/v1/vault/{cred_id}/rotate",
            headers={"Authorization": f"Bearer {owner_token}"},
            json={"secret_value": "new-secret-123456"},
        )
        assert rot_after_rev.status_code == 422

        # Delete
        del_resp = client.delete(
            f"/api/v1/vault/{cred_id}",
            headers={"Authorization": f"Bearer {owner_token}"},
        )
        assert del_resp.status_code == 204
        assert (
            client.get(
                f"/api/v1/vault/{cred_id}",
                headers={"Authorization": f"Bearer {owner_token}"},
            ).status_code
            == 404
        )


def test_human_approval_gates_endpoints_and_enforcement(tmp_path: Path) -> None:
    client, session_factory = _build_client(tmp_path)
    with client:
        _owner_id, owner_token = _register_and_auth(
            client, session_factory, email="app-owner@codelens.local"
        )
        dev_id, dev_token = _register_and_auth(
            client, session_factory, email="app-dev@codelens.local"
        )
        project_id = _create_project(client, owner_token, name="Approval Proj")

        # Add dev as project developer
        with session_factory() as db:
            db.add(ProjectMember(project_id=project_id, user_id=dev_id, role="developer"))
            db.commit()

        for action_type in (
            "destructive_action",
            "db_schema_change",
            "git_push",
            "production_deployment",
            "sensitive_mcp_tool",
        ):
            req = client.post(
                "/api/v1/approvals",
                headers={"Authorization": f"Bearer {dev_token}"},
                json={
                    "project_id": project_id,
                    "action_type": action_type,
                    "resource_id": f"res-{action_type}",
                    "details": {"target": action_type},
                },
            )
            assert req.status_code == 201, req.text
            assert req.json()["status"] == "pending"

        list_resp = client.get(
            f"/api/v1/approvals?project_id={project_id}&action_type=db_schema_change",
            headers={"Authorization": f"Bearer {dev_token}"},
        )
        assert list_resp.status_code == 200
        approvals = list_resp.json()
        assert len(approvals) == 1
        gate_id = approvals[0]["id"]

        # Developer cannot approve
        dev_approve = client.post(
            f"/api/v1/approvals/{gate_id}/approve",
            headers={"Authorization": f"Bearer {dev_token}"},
            json={"reason": "self-approve"},
        )
        assert dev_approve.status_code == 404

        # Enforcement blocks while pending
        with session_factory() as db:
            with pytest.raises(ApprovalRequiredError):
                ApprovalService().assert_approved(
                    db,
                    approval_id=gate_id,
                    project_id=project_id,
                    action_type="db_schema_change",
                )

        # Owner approves
        owner_approve = client.post(
            f"/api/v1/approvals/{gate_id}/approve",
            headers={"Authorization": f"Bearer {owner_token}"},
            json={"reason": "Reviewed migration"},
        )
        assert owner_approve.status_code == 200
        assert owner_approve.json()["status"] == "approved"
        assert owner_approve.json()["decision_reason"] == "Reviewed migration"

        # Enforcement succeeds after approval
        with session_factory() as db:
            approved = ApprovalService().assert_approved(
                db,
                approval_id=gate_id,
                project_id=project_id,
                action_type="db_schema_change",
            )
            assert approved.id == gate_id

        # Cannot re-decide
        re_reject = client.post(
            f"/api/v1/approvals/{gate_id}/reject",
            headers={"Authorization": f"Bearer {owner_token}"},
            json={"reason": "too late"},
        )
        assert re_reject.status_code == 422

        # Create another and reject it
        push_req = client.post(
            "/api/v1/approvals",
            headers={"Authorization": f"Bearer {dev_token}"},
            json={"project_id": project_id, "action_type": "git_merge"},
        )
        push_id = push_req.json()["id"]
        rej_resp = client.post(
            f"/api/v1/approvals/{push_id}/reject",
            headers={"Authorization": f"Bearer {owner_token}"},
            json={"reason": "Failing CI"},
        )
        assert rej_resp.status_code == 200
        assert rej_resp.json()["status"] == "rejected"


def test_audit_export_and_usage_quotas(tmp_path: Path) -> None:
    client, session_factory = _build_client(tmp_path)
    with client:
        admin_id, admin_token = _register_and_auth(
            client, session_factory, email="admin@codelens.local", role="admin"
        )
        user_id, user_token = _register_and_auth(
            client, session_factory, email="quota-user@codelens.local"
        )
        project_id = _create_project(client, user_token, name="Quota Proj")

        # Update user's vault_credentials quota to 1 (admin only)
        non_admin_set = client.put(
            f"/api/v1/quotas/users/{user_id}",
            headers={"Authorization": f"Bearer {user_token}"},
            json={"metric": "vault_credentials", "limit_value": 1},
        )
        assert non_admin_set.status_code == 403

        admin_set = client.put(
            f"/api/v1/quotas/users/{user_id}",
            headers={"Authorization": f"Bearer {admin_token}"},
            json={"metric": "vault_credentials", "limit_value": 1},
        )
        assert admin_set.status_code == 200
        assert admin_set.json()["limit_value"] == 1

        # Update project quota as project owner
        proj_set = client.put(
            f"/api/v1/quotas/projects/{project_id}",
            headers={"Authorization": f"Bearer {user_token}"},
            json={"metric": "agent_runs", "limit_value": 25, "window_seconds": 3600},
        )
        assert proj_set.status_code == 200
        assert proj_set.json()["limit_value"] == 25

        # First vault credential succeeds, second hits 429 quota exceeded
        v1 = client.post(
            "/api/v1/vault",
            headers={"Authorization": f"Bearer {user_token}"},
            json={
                "name": "Key 1",
                "credential_type": "github_token",
                "secret_value": "ghp_1234567890abcdef",
            },
        )
        assert v1.status_code == 201
        v2 = client.post(
            "/api/v1/vault",
            headers={"Authorization": f"Bearer {user_token}"},
            json={
                "name": "Key 2",
                "credential_type": "github_token",
                "secret_value": "ghp_abcdef1234567890",
            },
        )
        assert v2.status_code == 429

        # Check /quotas/me and /quotas/projects/{project_id}
        me_quotas = client.get(
            "/api/v1/quotas/me",
            headers={"Authorization": f"Bearer {user_token}"},
        )
        assert me_quotas.status_code == 200
        vc_quota = next(q for q in me_quotas.json() if q["metric"] == "vault_credentials")
        assert vc_quota["used_value"] == 1
        assert vc_quota["remaining_value"] == 0

        proj_quotas = client.get(
            f"/api/v1/quotas/projects/{project_id}",
            headers={"Authorization": f"Bearer {user_token}"},
        )
        assert proj_quotas.status_code == 200

        # Audit list & export (JSON and CSV)
        audit_list = client.get(
            "/api/v1/audit",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert audit_list.status_code == 200
        assert len(audit_list.json()) >= 2

        export_json = client.get(
            "/api/v1/audit/export?format=json",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert export_json.status_code == 200
        assert "audit_logs.json" in export_json.headers["content-disposition"]

        export_csv = client.get(
            "/api/v1/audit/export?format=csv",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert export_csv.status_code == 200
        assert "audit_logs.csv" in export_csv.headers["content-disposition"]
        rows = list(csv.reader(io.StringIO(export_csv.text)))
        assert rows[0][0] == "id"
        assert len(rows) >= 3
        assert admin_id


def test_auth_register_and_password_reset_rate_limiting(
    tmp_path: Path, monkeypatch
) -> None:
    from backend.app.api.v1.endpoints import auth as auth_endpoints

    settings = get_settings()
    monkeypatch.setattr(
        auth_endpoints,
        "get_settings",
        lambda: settings.model_copy(
            update={
                "auth_register_rate_limit": 2,
                "auth_reset_rate_limit": 2,
                "auth_rate_limit_window_seconds": 60,
            }
        ),
    )

    client, _ = _build_client(tmp_path)
    with client:
        for idx in range(2):
            r = client.post(
                "/api/v1/auth/register",
                json={
                    "email": f"rl-{idx}@codelens.local",
                    "full_name": "Rate User",
                    "password": "StrongPassword123!",
                },
            )
            assert r.status_code == 201

        r_blocked = client.post(
            "/api/v1/auth/register",
            json={
                "email": "rl-blocked@codelens.local",
                "full_name": "Rate User",
                "password": "StrongPassword123!",
            },
        )
        assert r_blocked.status_code == 429

        for _ in range(2):
            res = client.post(
                "/api/v1/auth/password/reset",
                json={"token": "x" * 32, "new_password": "NewPassword123!"},
            )
            assert res.status_code in {403, 503}

        res_blocked = client.post(
            "/api/v1/auth/password/reset",
            json={"token": "x" * 32, "new_password": "NewPassword123!"},
        )
        assert res_blocked.status_code == 429


def test_audit_csv_neutralizes_formula_injection(tmp_path: Path) -> None:
    from backend.app.audit.service import AuditService

    client, session_factory = _build_client(tmp_path)
    with client:
        user_id, token = _register_and_auth(client, session_factory, email="csv-owner@codelens.local")
        headers = {"Authorization": f"Bearer {token}"}
        create_res = client.post(
            "/api/v1/projects",
            headers=headers,
            json={"name": "Formula Test Project", "description": "formula test"},
        )
        assert create_res.status_code == 201
        project_id = create_res.json()["id"]

        with session_factory() as db:
            AuditService().record(
                db,
                actor_id=user_id,
                project_id=project_id,
                action="=CMD('calc')",
                resource_type="@SUM(A1)",
                resource_id="+SUM(1,2)",
                details={"formula": "-1+1"},
            )
            db.commit()

        csv_res = client.get(
            f"/api/v1/audit/export?format=csv&project_id={project_id}",
            headers=headers,
        )
        assert csv_res.status_code == 200
        rows = list(csv.reader(io.StringIO(csv_res.text)))
        assert len(rows) >= 2
        for row in rows[1:]:
            for cell in row:
                if cell:
                    assert cell[0] not in {"=", "+", "-", "@", "\t", "\r"}
        assert any(row[4] == "'=CMD('calc')" and row[6] == "'+SUM(1,2)" for row in rows[1:])


def test_rate_limit_fails_closed_in_production(monkeypatch) -> None:
    from fastapi import HTTPException
    from redis.exceptions import RedisError

    from backend.app.core import rate_limit

    settings = get_settings()
    monkeypatch.setattr(
        rate_limit,
        "get_settings",
        lambda: settings.model_copy(update={"app_env": "production", "secret_key": "x" * 40, "vault_master_key": "y" * 40}),
    )

    def _broken_redis():
        raise RedisError("redis down")

    monkeypatch.setattr(rate_limit, "get_redis_client", _broken_redis)
    with pytest.raises(HTTPException) as exc_info:
        rate_limit.check_rate_limit("rl:prod:test", limit=5, window_seconds=60)
    assert exc_info.value.status_code == 503
