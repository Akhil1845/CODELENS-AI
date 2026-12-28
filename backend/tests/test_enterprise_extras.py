"""Tests for Visual UI Builder, Plugin Governance, SAML/OIDC SSO, and Python SDK."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from backend.app.core.storage import FileStorageService
from backend.app.database.session import Base, create_db_engine, get_db, get_session_factory
from backend.app.dependencies.services import get_import_manager, get_project_service
from backend.app.main import create_app
from backend.app.projects.service import ProjectService
from backend.app.repository.service import RepositoryImportManager
from sdk.python.codelens_sdk import CodeLensClient


def _build_client(tmp_path: Path) -> TestClient:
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
    return TestClient(app)


def test_visual_ui_builder_plugins_sso_and_sdk(tmp_path: Path) -> None:
    sdk = CodeLensClient(base_url="http://127.0.0.1:8000/api/v1")
    assert sdk.base_url == "http://127.0.0.1:8000/api/v1"

    client = _build_client(tmp_path)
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
        headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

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

        # 2. Plugin Governance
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
        assert client.post(f"/api/v1/plugins/{pid}/approve", headers=headers).json()["status"] == "enabled"
        assert client.post(f"/api/v1/plugins/{pid}/revoke", headers=headers).json()["status"] == "revoked"

        # 3. SAML / OIDC SSO Provider Config
        org = client.post("/api/v1/organizations", headers=headers, json={"name": "SSO Corp"})
        assert org.status_code == 201
        org_id = org.json()["id"]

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
        listed = client.get(f"/api/v1/sso/providers?organization_id={org_id}", headers=headers)
        assert listed.status_code == 200 and len(listed.json()) == 1
