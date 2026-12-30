"""Regression tests for Voice-to-Code (REQ-62) and Legal License Counsel (REQ-65)."""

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
    engine = create_db_engine(f"sqlite:///{tmp_path / 'v2_final.sqlite'}")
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


def test_voice_command_and_legal_counsel(tmp_path: Path) -> None:
    with _build_client(tmp_path) as client:
        reg = client.post(
            "/api/v1/auth/register",
            json={
                "email": "v2final@codelens.local",
                "full_name": "V2 Final",
                "password": "StrongPassword123!",
            },
        )
        assert reg.status_code == 201
        headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

        proj = client.post(
            "/api/v1/projects",
            headers=headers,
            json={"name": "FinalScope", "source_type": "local_directory"},
        )
        assert proj.status_code == 201
        pid = proj.json()["id"]
        ws = Path(proj.json()["workspace_path"])
        ws.mkdir(parents=True, exist_ok=True)
        (ws / "LICENSE").write_text("GNU GENERAL PUBLIC LICENSE Version 3, GPL-3.0", encoding="utf-8")

        legal = client.post(
            "/api/v1/security/legal-review",
            headers=headers,
            json={"project_id": pid, "policy": "permissive_only"},
        )
        assert legal.status_code == 200
        assert legal.json()["status"] == "counsel_review_required"
        assert "not formal legal advice" in legal.json()["disclaimer"]

        voice = client.post(
            "/api/v1/chat/voice-command",
            headers=headers,
            json={"project_id": pid, "transcript": "run security scan on this project"},
        )
        assert voice.status_code == 200
        assert voice.json()["intent"] == "security_scan"
        assert voice.json()["conversation_id"]
