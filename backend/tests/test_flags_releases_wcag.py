"""Tests for WCAG accessibility scanner, feature flags, releases, and collaboration comments."""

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
    engine = create_db_engine(f"sqlite:///{tmp_path / 'flags_releases.sqlite'}")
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


def test_wcag_accessibility_flags_releases_and_comments(tmp_path: Path) -> None:
    client = _build_client(tmp_path)
    with client:
        reg = client.post(
            "/api/v1/auth/register",
            json={
                "email": "wcag-owner@codelens.local",
                "full_name": "WCAG Owner",
                "password": "StrongPassword123!",
            },
        )
        assert reg.status_code == 201
        headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

        # Create project and upload a ZIP with an HTML file containing WCAG issues
        import io
        import zipfile

        proj = client.post(
            "/api/v1/projects",
            headers=headers,
            json={"name": "WCAG Sample", "description": "Accessibility scan test"},
        )
        assert proj.status_code == 201
        pid = proj.json()["id"]

        zbuf = io.BytesIO()
        with zipfile.ZipFile(zbuf, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(
                "index.html",
                '<html><body><img src="logo.png"><input type="text"><div onclick="go()">Click</div></body></html>',
            )
        up = client.post(
            f"/api/v1/projects/{pid}/upload",
            headers=headers,
            files={"file": ("ui.zip", zbuf.getvalue(), "application/zip")},
        )
        assert up.status_code == 200

        # 1. WCAG Accessibility Scan
        wcag = client.post("/api/v1/security/accessibility", headers=headers, json={"project_id": pid})
        assert wcag.status_code == 200
        assert wcag.json()["findings_count"] >= 4

        # 2. Feature Flags CRUD & Toggle
        flg = client.post(
            "/api/v1/flags",
            headers=headers,
            json={"key": "enable_wcag_gate", "environment": "staging", "enabled": False, "project_id": pid},
        )
        assert flg.status_code == 201
        fid = flg.json()["id"]
        tog = client.patch(f"/api/v1/flags/{fid}", headers=headers, json={"enabled": True})
        assert tog.status_code == 200 and tog.json()["enabled"] is True
        assert client.delete(f"/api/v1/flags/{fid}", headers=headers).status_code == 204

        # 3. Releases Create & Publish
        rel = client.post(
            "/api/v1/releases",
            headers=headers,
            json={"project_id": pid, "version": "v1.0.0", "title": "Initial Release"},
        )
        assert rel.status_code == 201
        rid = rel.json()["id"]
        pub = client.post(f"/api/v1/releases/{rid}/publish", headers=headers)
        assert pub.status_code == 200 and pub.json()["status"] == "published"

        # 4. Collaboration Review Comments
        cm = client.post(
            f"/api/v1/projects/{pid}/comments",
            headers=headers,
            json={"file_path": "index.html", "line_number": 1, "body": "Add alt text to logo."},
        )
        assert cm.status_code == 201
        cid = cm.json()["id"]
        res = client.post(f"/api/v1/projects/{pid}/comments/{cid}/resolve", headers=headers)
        assert res.status_code == 200 and res.json()["resolved"] is True
