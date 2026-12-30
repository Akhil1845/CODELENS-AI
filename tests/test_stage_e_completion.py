"""Regression tests for persisted memory, MCP servers, evaluations, Ollama hardware, and SIEM config."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from backend.app.core.storage import FileStorageService
from backend.app.database.session import Base, create_db_engine, get_db, get_session_factory
from backend.app.dependencies.services import get_import_manager, get_project_service
from backend.app.main import create_app
from backend.app.models.entities import User
from backend.app.projects.service import ProjectService
from backend.app.repository.service import RepositoryImportManager
from shared.enums import UserRole


def _setup_client(tmp_path: Path):
    db_file = tmp_path / "stage_e.sqlite"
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
    return app, session_factory


def test_persisted_memory_mcp_evals_and_siem(tmp_path: Path) -> None:
    app, session_factory = _setup_client(tmp_path)
    with TestClient(app) as client:
        reg = client.post(
            "/api/v1/auth/register",
            json={
                "email": "akhil-stage-e@codelens.local",
                "full_name": "Akhil",
                "password": "StrongPassword123!",
            },
        )
        assert reg.status_code == 201
        token = reg.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        proj = client.post(
            "/api/v1/projects",
            headers=headers,
            json={"name": "StageE", "source_type": "local_directory"},
        )
        assert proj.status_code == 201
        pid = proj.json()["id"]

        # 1. Hardware check
        hw = client.get("/api/v1/knowledge/ollama/hardware", headers=headers)
        assert hw.status_code == 200
        assert hw.json()["cpu_cores"] >= 1

        # 2. Persistent memory CRUD
        m_create = client.post(
            f"/api/v1/knowledge/memory/{pid}",
            headers=headers,
            json={"memory_type": "decision", "title": "Use Postgres", "content": "AES-GCM vault"},
        )
        assert m_create.status_code == 201
        mid = m_create.json()["id"]
        m_list = client.get(f"/api/v1/knowledge/memory/{pid}", headers=headers)
        assert m_list.status_code == 200
        assert len(m_list.json()["persisted_entries"]) == 1
        m_patch = client.patch(
            f"/api/v1/knowledge/memory/{pid}/{mid}",
            headers=headers,
            json={"title": "Use Postgres 16"},
        )
        assert m_patch.status_code == 200
        assert m_patch.json()["title"] == "Use Postgres 16"
        m_del = client.delete(f"/api/v1/knowledge/memory/{pid}/{mid}", headers=headers)
        assert m_del.status_code == 200

        # 3. Persisted MCP servers + health + delete
        mcp_reg = client.post(
            "/api/v1/agents/mcp/servers",
            headers=headers,
            json={
                "name": "LocalFS",
                "transport": "stdio",
                "endpoint_or_command": "npx @modelcontextprotocol/server-filesystem",
                "requires_approval": True,
            },
        )
        assert mcp_reg.status_code == 201
        slug = mcp_reg.json()["id"]
        mcp_hlth = client.post(f"/api/v1/agents/mcp/servers/{slug}/health", headers=headers)
        assert mcp_hlth.status_code == 200
        assert mcp_hlth.json()["last_health_status"] == "configured_stdio"

        # Non-admin cannot approve MCP or configure SIEM
        mcp_app_denied = client.post(f"/api/v1/agents/mcp/servers/{slug}/approve", headers=headers)
        assert mcp_app_denied.status_code == 403
        siem_denied = client.get("/api/v1/audit/siem/config", headers=headers)
        assert siem_denied.status_code == 403

        # Promote user to ADMIN and verify MCP approval + SIEM config
        with session_factory() as db:
            u = db.query(User).filter(User.email == "akhil-stage-e@codelens.local").first()
            assert u is not None
            u.role = UserRole.ADMIN
            db.commit()

        mcp_app_ok = client.post(f"/api/v1/agents/mcp/servers/{slug}/approve", headers=headers)
        assert mcp_app_ok.status_code == 200
        assert mcp_app_ok.json()["approved"] is True
        assert client.delete(f"/api/v1/agents/mcp/servers/{slug}", headers=headers).status_code == 200

        siem_bad = client.put(
            "/api/v1/audit/siem/config",
            headers=headers,
            json={"provider": "webhook", "endpoint_url": "http://127.0.0.1:9999/hook", "enabled": True},
        )
        assert siem_bad.status_code == 422

        siem_ok = client.put(
            "/api/v1/audit/siem/config",
            headers=headers,
            json={
                "provider": "datadog",
                "endpoint_url": "https://http-intake.logs.datadoghq.com/api/v2/logs",
                "bearer_token": "dd-secret-token-1234",
                "enabled": True,
            },
        )
        assert siem_ok.status_code == 200
        assert "dd-secret-token-1234" not in siem_ok.text

        # 4. Evaluations
        ev_run = client.post(
            f"/api/v1/agents/evaluations/{pid}",
            headers=headers,
            json={"dataset_name": "core_smoke", "model_name": "deterministic-analyzer"},
        )
        assert ev_run.status_code == 201
        assert ev_run.json()["accuracy_score"] == 1.0
        ev_list = client.get(f"/api/v1/agents/evaluations/{pid}", headers=headers)
        assert ev_list.status_code == 200
        assert len(ev_list.json()) == 1
