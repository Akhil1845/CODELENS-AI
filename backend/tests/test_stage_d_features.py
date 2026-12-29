"""Tests for Stage D: Vault-backed cloud deployers and GitHub connection status."""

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


def _build_client(tmp_path: Path) -> TestClient:
    engine = create_db_engine(f"sqlite:///{tmp_path / 'stage_d.sqlite'}")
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


def test_cloud_deploy_approval_gate_missing_cred_and_github_status(tmp_path: Path) -> None:
    client = _build_client(tmp_path)
    with client:
        reg = client.post(
            "/api/v1/auth/register",
            json={
                "email": "staged@codelens.local",
                "full_name": "Stage D",
                "password": "StrongPassword123!",
            },
        )
        assert reg.status_code == 201
        headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
        client.cookies.clear()

        proj = client.post(
            "/api/v1/projects",
            json={"name": "StageD Proj", "description": "Deploy test"},
            headers=headers,
        )
        assert proj.status_code == 201
        pid = proj.json()["id"]

        # Without explicit approval -> 409
        unapproved = client.post(
            "/api/v1/deployment/cloud/deploy",
            json={"project_id": pid, "provider": "vercel", "approved": False},
            headers=headers,
        )
        assert unapproved.status_code == 409

        # Approved but missing Vault credential -> clear setup instructions
        missing = client.post(
            "/api/v1/deployment/cloud/deploy",
            json={"project_id": pid, "provider": "vercel", "approved": True},
            headers=headers,
        )
        assert missing.status_code == 200
        assert missing.json()["status"] == "missing_credential"
        assert "Credential Vault" in missing.json()["setup_instructions"]

        # GitHub status returns safe response without plaintext
        gh = client.get("/api/v1/github/status", headers=headers)
        assert gh.status_code == 200
        assert "main" in gh.json()["protected_branches"]
