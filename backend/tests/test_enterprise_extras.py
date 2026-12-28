"""Tests for Visual UI Builder, Plugin Governance, SAML/OIDC SSO, and Python SDK."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from backend.app.core.storage import FileStorageService
from backend.app.database.session import Base, create_db_engine, get_db, get_session_factory
from backend.app.dependencies.services import get_import_manager, get_project_service
from backend.app.main import create_app
from backend.app.models.entities import OrganizationMembership, User
from backend.app.projects.service import ProjectService
from backend.app.repository.service import RepositoryImportManager
from sdk.python.codelens_sdk import CodeLensClient


def _build_client(tmp_path: Path) -> tuple[TestClient, object]:
    engine = create_db_engine(f"sqlite:///{tmp_path / 'enterprise_extras.sqlite'}")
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


def test_visual_ui_builder_plugins_sso_and_sdk(tmp_path: Path) -> None:
    sdk = CodeLensClient(base_url="http://127.0.0.1:8000/api/v1")
    assert sdk.base_url == "http://127.0.0.1:8000/api/v1"

    client, session_factory = _build_client(tmp_path)
    with client:
        reg = client.post(
            "/api/v1/auth/register",
            json={
                "email": "enterprise-owner@codelens.local",
                "full_name": "Enterprise Owner",
                "password": "StrongPassword123!",
            },
        )
        assert reg.status_code == 201
        owner_id = reg.json()["user"]["id"]
        headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

        # Register independent admin + ordinary users for RBAC / plugin approval tests
        admin_reg = client.post(
            "/api/v1/auth/register",
            json={
                "email": "independent-admin@codelens.local",
                "full_name": "Independent Admin",
                "password": "StrongPassword123!",
            },
        )
        assert admin_reg.status_code == 201
        admin_id = admin_reg.json()["user"]["id"]
        with session_factory() as db:
            admin_user = db.query(User).filter(User.id == admin_id).first()
            assert admin_user is not None
            admin_user.role = "admin"
            db.commit()
        admin_login = client.post(
            "/api/v1/auth/login",
            json={"email": "independent-admin@codelens.local", "password": "StrongPassword123!"},
        )
        admin_headers = {"Authorization": f"Bearer {admin_login.json()['access_token']}"}

        other_reg = client.post(
            "/api/v1/auth/register",
            json={
                "email": "ordinary-user@codelens.local",
                "full_name": "Ordinary User",
                "password": "StrongPassword123!",
            },
        )
        other_headers = {"Authorization": f"Bearer {other_reg.json()['access_token']}"}

        # 1. Visual UI Builder
        ui_res = client.post(
            "/api/v1/generator/ui",
            headers=headers,
            json={
                "component_name": "Metrics Dashboard",
                "prompt": "Responsive dashboard grid with search filter form and metric cards",
                "design_notes": "Use accessible labels",
            },
        )
        assert ui_res.status_code == 200
        ui_json = ui_res.json()
        assert ui_json["component_name"] == "MetricsDashboard"
        assert "export function MetricsDashboard" in ui_json["tsx_code"]
        assert "describe('MetricsDashboard'" in ui_json["test_code"]

        # 2. Plugin Governance (SEC-002: independent admin only, no self-approval)
        plg = client.post(
            "/api/v1/plugins",
            headers=headers,
            json={
                "name": "sonar-bridge",
                "version": "1.0.0",
                "permissions": ["read:findings"],
            },
        )
        assert plg.status_code == 201
        pid = plg.json()["id"]
        assert plg.json()["status"] == "pending_review"
        # Owner self-approval rejected (403)
        assert client.post(f"/api/v1/plugins/{pid}/approve", headers=headers).status_code == 403
        # Ordinary user approval rejected (403)
        assert client.post(f"/api/v1/plugins/{pid}/approve", headers=other_headers).status_code == 403
        # Unauthorized revoke rejected (404)
        assert client.post(f"/api/v1/plugins/{pid}/revoke", headers=other_headers).status_code == 404
        # Independent admin approves -> enabled + approved_by recorded
        approved = client.post(f"/api/v1/plugins/{pid}/approve", headers=admin_headers)
        assert approved.status_code == 200
        assert approved.json()["status"] == "enabled"
        assert approved.json()["approved_by"] == admin_id
        # Even if a platform admin owns a plugin, they cannot self-approve it
        admin_plg = client.post(
            "/api/v1/plugins",
            headers=admin_headers,
            json={"name": "admin-own-plugin", "version": "1.0.0", "permissions": []},
        )
        assert admin_plg.status_code == 201
        assert client.post(f"/api/v1/plugins/{admin_plg.json()['id']}/approve", headers=admin_headers).status_code == 403
        assert client.post(f"/api/v1/plugins/{pid}/revoke", headers=headers).json()["status"] == "revoked"

        # 3. SAML / OIDC SSO Provider Config (SEC-001: OWNER/ADMIN only)
        org = client.post("/api/v1/organizations", headers=headers, json={"name": "SSO Corp"})
        assert org.status_code == 201
        org_id = org.json()["id"]

        # Add org admin, developer, and viewer members
        for email_addr, api_role in [
            ("sso-admin@codelens.local", "maintainer"),
            ("sso-dev@codelens.local", "developer"),
            ("sso-viewer@codelens.local", "viewer"),
        ]:
            m_reg = client.post(
                "/api/v1/auth/register",
                json={"email": email_addr, "full_name": api_role, "password": "StrongPassword123!"},
            )
            assert m_reg.status_code == 201
            add_m = client.post(
                f"/api/v1/organizations/{org_id}/members",
                headers=headers,
                json={"email": email_addr, "role": api_role},
            )
            assert add_m.status_code in {200, 201}
            if email_addr == "sso-admin@codelens.local":
                with session_factory() as db:
                    mem = (
                        db.query(OrganizationMembership)
                        .filter(
                            OrganizationMembership.organization_id == org_id,
                            OrganizationMembership.user_id == m_reg.json()["user"]["id"],
                        )
                        .first()
                    )
                    assert mem is not None
                    mem.role = "admin"
                    db.commit()

        sso_admin_hdr = {
            "Authorization": f"Bearer {client.post('/api/v1/auth/login', json={'email': 'sso-admin@codelens.local', 'password': 'StrongPassword123!'}).json()['access_token']}"
        }
        sso_dev_hdr = {
            "Authorization": f"Bearer {client.post('/api/v1/auth/login', json={'email': 'sso-dev@codelens.local', 'password': 'StrongPassword123!'}).json()['access_token']}"
        }
        sso_viewer_hdr = {
            "Authorization": f"Bearer {client.post('/api/v1/auth/login', json={'email': 'sso-viewer@codelens.local', 'password': 'StrongPassword123!'}).json()['access_token']}"
        }

        # Developer and Viewer cannot create SSO providers (403)
        for blocked_hdr in (sso_dev_hdr, sso_viewer_hdr):
            r_blk = client.post(
                "/api/v1/sso/providers",
                headers=blocked_hdr,
                json={
                    "organization_id": org_id,
                    "protocol": "saml",
                    "entity_id": "urn:sso:blocked",
                    "sso_url": "https://idp.example.com/saml/login",
                },
            )
            assert r_blk.status_code == 403

        # Org Admin can create SSO provider (201)
        admin_sso = client.post(
            "/api/v1/sso/providers",
            headers=sso_admin_hdr,
            json={
                "organization_id": org_id,
                "protocol": "oidc",
                "entity_id": "urn:sso:admin",
                "sso_url": "https://idp.example.com/oidc/login",
                "enabled": True,
            },
        )
        assert admin_sso.status_code == 201

        bad_sso = client.post(
            "/api/v1/sso/providers",
            headers=headers,
            json={
                "organization_id": org_id,
                "protocol": "saml",
                "entity_id": "urn:sso:corp",
                "sso_url": "http://insecure.example.com/sso",
            },
        )
        assert bad_sso.status_code == 422

        # Org Owner can create SSO provider (201)
        good_sso = client.post(
            "/api/v1/sso/providers",
            headers=headers,
            json={
                "organization_id": org_id,
                "protocol": "saml",
                "entity_id": "urn:sso:corp",
                "sso_url": "https://idp.example.com/saml/login",
                "enabled": True,
            },
        )
        assert good_sso.status_code == 201
        assert owner_id != admin_id
        listed = client.get(f"/api/v1/sso/providers?organization_id={org_id}", headers=headers)
        assert listed.status_code == 200 and len(listed.json()) == 2
