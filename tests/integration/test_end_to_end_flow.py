"""End-to-end integration test linking Backend, Storage, RAG, Intelligence, Code, Security, DevOps, and LangGraph."""

from __future__ import annotations

import os
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.core.storage import FileStorageService
from backend.app.database.session import Base, create_db_engine, get_db, get_session_factory
from backend.app.dependencies.services import get_import_manager, get_project_service
from backend.app.main import create_app
from backend.app.projects.service import ProjectService
from backend.app.repository.service import RepositoryImportManager


def test_full_modular_monolith_pipeline(tmp_path: Path) -> None:
    # Prepare sample local repository
    sample_repo = tmp_path / "sample_repo"
    sample_repo.mkdir()
    (sample_repo / "requirements.txt").write_text("fastapi==0.115.0\n", encoding="utf-8")
    (sample_repo / "main.py").write_text(
        "from fastapi import FastAPI\n"
        "app = FastAPI()\n"
        "@app.get('/status')\n"
        "def status_endpoint():\n"
        '    """Return live service health."""\n'
        "    return {'status': 'ok'}\n",
        encoding="utf-8",
    )

    storage_root = tmp_path / "storage"
    os.environ["STORAGE_ROOT"] = str(storage_root)
    get_settings.cache_clear()
    engine = create_db_engine(f"sqlite:///{tmp_path / 'integration.sqlite'}")
    Base.metadata.create_all(bind=engine)
    session_factory = get_session_factory(engine)
    storage = FileStorageService(storage_root=storage_root)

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

    with TestClient(app) as client:
        registered = client.post(
            "/api/v1/auth/register",
            json={
                "email": "integration-user@codelens.local",
                "full_name": "Integration User",
                "password": "IntegrationPassword123!",
            },
        )
        assert registered.status_code == 201
        headers = {"Authorization": f"Bearer {registered.json()['access_token']}"}

        imp = client.post(
            "/api/v1/projects/import",
            json={
                "name": "Sample FastAPI App",
                "source_type": "local_directory",
                "source_uri": str(sample_repo),
                "auto_index": True,
            },
            headers=headers,
        )
        assert imp.status_code == 201
        project_id = imp.json()["project"]["id"]
        assert imp.json()["indexing"]["indexed_files"] >= 2

        intel = client.post(
            "/api/v1/intelligence/analyze",
            json={"project_id": project_id},
            headers=headers,
        )
        assert intel.status_code == 200
        assert any(fw["name"] == "FastAPI" for fw in intel.json()["frameworks"])

        code = client.post(
            "/api/v1/code/analyze",
            json={"project_id": project_id},
            headers=headers,
        )
        assert code.status_code == 200
        assert code.json()["files_analyzed"] == 1

        sec = client.post(
            "/api/v1/security/scan",
            json={"project_id": project_id},
            headers=headers,
        )
        assert sec.status_code == 200

        chat = client.post(
            "/api/v1/chat/ask",
            json={"project_id": project_id, "question": "status_endpoint"},
            headers=headers,
        )
        assert chat.status_code == 200
        assert len(chat.json()["citations"]) >= 1

        agents = client.post(
            "/api/v1/agents/run",
            json={
                "project_id": project_id,
                "instruction": "Analyze full project",
                "agents": ["project_analysis", "code_analysis", "security", "devops"],
            },
            headers=headers,
        )
        assert agents.status_code == 200
        assert "project_analysis" in agents.json()["agent_outputs"]

        agg = client.get(f"/api/v1/projects/{project_id}/report", headers=headers)
        assert agg.status_code == 200
        assert len(agg.json()["reports"]) >= 2
        assert len(agg.json()["agent_executions"]) == 1

        # Clean up test project vectors from shared Chroma persistence directory
        del_resp = client.delete(f"/api/v1/knowledge/{project_id}", headers=headers)
        assert del_resp.status_code == 200
