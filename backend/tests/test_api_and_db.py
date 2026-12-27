"""Backend API, authentication, SQLAlchemy schema, and safe upload tests."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from backend.app.core.storage import FileStorageService
from backend.app.database.session import Base, create_db_engine, get_db, get_session_factory
from backend.app.dependencies.services import get_import_manager, get_project_service
from backend.app.main import create_app
from backend.app.models import __all__ as orm_models
from backend.app.projects.service import ProjectService
from backend.app.repository.service import RepositoryImportManager


def _build_test_client(tmp_path: Path) -> TestClient:
    db_file = tmp_path / "test_backend.sqlite"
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
    return TestClient(app)


def test_all_18_sqlalchemy_models_exported() -> None:
    assert len(orm_models) == 18


def test_health_and_project_crud_and_safe_zip_upload(tmp_path: Path) -> None:
    with _build_test_client(tmp_path) as client:
        health_resp = client.get("/api/v1/health")
        assert health_resp.status_code == 200
        health_data = health_resp.json()
        assert health_data["app_name"] == "CodeLens AI"
        db_comp = next(c for c in health_data["components"] if c["name"] == "database")
        assert db_comp["healthy"] is True

        # Register + login + RBAC check
        reg = client.post(
            "/api/v1/auth/register",
            json={
                "email": "dev1@codelens.local",
                "full_name": "Dev One",
                "password": "SecurePassword123!",
            },
        )
        assert reg.status_code == 201
        token = reg.json()["access_token"]

        me = client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {token}"})
        assert me.status_code == 200
        assert me.json()["email"] == "dev1@codelens.local"

        # Developer role cannot list all users (requires ADMIN/OWNER)
        forbidden = client.get("/api/v1/users", headers={"Authorization": f"Bearer {token}"})
        assert forbidden.status_code == 403

        # Create project
        created = client.post(
            "/api/v1/projects",
            json={
                "name": "Demo Service",
                "source_type": "zip_archive",
                "description": "Uploaded archive test",
            },
        )
        assert created.status_code == 201
        project_id = created.json()["id"]

        # Valid ZIP upload
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("app/main.py", "def hello():\n    return 'world'\n")
        buf.seek(0)
        up = client.post(
            f"/api/v1/projects/{project_id}/upload",
            files={"file": ("demo.zip", buf.getvalue(), "application/zip")},
        )
        assert up.status_code == 200
        assert up.json()["synced_files"] == 1

        files_resp = client.get(f"/api/v1/projects/{project_id}/files")
        assert files_resp.status_code == 200
        assert files_resp.json()[0]["relative_path"] == "app/main.py"

        # Zip-slip traversal upload MUST be rejected with 403
        bad_buf = io.BytesIO()
        with zipfile.ZipFile(bad_buf, "w") as zf:
            zf.writestr("../../evil.txt", "pwned")
        bad_buf.seek(0)
        bad_up = client.post(
            f"/api/v1/projects/{project_id}/upload",
            files={"file": ("evil.zip", bad_buf.getvalue(), "application/zip")},
        )
        assert bad_up.status_code == 403


def test_invalid_project_id_validation(tmp_path: Path) -> None:
    with _build_test_client(tmp_path) as client:
        resp = client.get("/api/v1/projects/!invalid!")
        assert resp.status_code == 422
