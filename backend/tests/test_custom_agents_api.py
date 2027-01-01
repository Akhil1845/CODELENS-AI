"""API tests for persisted custom agents: CRUD, registration, and orchestrated runs (REQ-47)."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.core.storage import FileStorageService
from backend.app.database.session import Base, create_db_engine, get_db, get_session_factory
from backend.app.dependencies.services import get_import_manager, get_project_service
from backend.app.main import create_app
from backend.app.projects.service import ProjectService
from backend.app.repository.service import RepositoryImportManager


@pytest.fixture(autouse=True)
def _cleanup_custom_agents() -> None:
    """Custom agents register into the process-wide AgentRegistry; unregister after each test."""
    yield
    from agent_engine.custom_agents.store import get_custom_agent_store
    from agent_engine.registry.registry import get_agent_registry

    registry = get_agent_registry()
    store = get_custom_agent_store()
    for definition in store.list_all():
        if registry.has(definition.agent_id):
            registry.unregister(definition.agent_id)
    for definition in list(store.list_all()):
        store.delete(definition.agent_id)


def _build_test_client(tmp_path: Path) -> TestClient:
    db_file = tmp_path / "test_custom_agents.sqlite"
    engine = create_db_engine(f"sqlite:///{db_file}")
    Base.metadata.create_all(bind=engine)
    session_factory = get_session_factory(engine)
    storage = FileStorageService(storage_root=tmp_path / "storage")

    app = create_app()

    def override_db():
        db = session_factory()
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


def _definition(agent_id: str = "api_custom", *, requires_approval: bool = False) -> dict:
    return {
        "agent_id": agent_id,
        "name": "API Custom Agent",
        "description": "Created via API",
        "steps": [
            {"id": "ls", "type": "tool", "tool_name": "list_files"},
            {
                "id": "check",
                "type": "condition",
                "source_step": "ls",
                "operator": "not_empty",
                "on_true": "done",
                "on_false": "done",
            },
            {"id": "done", "type": "tool", "tool_name": "parse_file_blocks", "arguments": {"text": ""}},
        ],
        "capabilities": ["custom_check"],
        "requires_approval": requires_approval,
    }


def _create_project(client: TestClient) -> str:
    project_id = client.post(
        "/api/v1/projects",
        json={"name": "Custom Agent Project", "source_type": "zip_archive"},
    ).json()["id"]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("app/main.py", "def hello():\n    return 'world'\n")
    client.post(
        f"/api/v1/projects/{project_id}/upload",
        files={"file": ("demo.zip", buf.getvalue(), "application/zip")},
    )
    return project_id


def test_custom_agent_crud_lifecycle(tmp_path: Path) -> None:
    with _build_test_client(tmp_path) as client:
        created = client.post("/api/v1/agents/custom", json={"definition": _definition()})
        assert created.status_code == 201, created.text
        body = created.json()
        assert body["agent_id"] == "api_custom"
        assert body["definition"]["steps"][0]["tool_name"] == "list_files"

        listed = client.get("/api/v1/agents/custom")
        assert listed.status_code == 200
        assert [a["agent_id"] for a in listed.json()] == ["api_custom"]

        fetched = client.get("/api/v1/agents/custom/api_custom")
        assert fetched.status_code == 200
        assert fetched.json()["name"] == "API Custom Agent"

        # Upsert via PUT with matching agent_id
        updated_def = _definition()
        updated_def["name"] = "Renamed Agent"
        put = client.put("/api/v1/agents/custom/api_custom", json={"definition": updated_def})
        assert put.status_code == 200
        assert put.json()["name"] == "Renamed Agent"

        # Mismatched path/body agent_id is rejected
        bad = _definition("other_id")
        mismatch = client.put("/api/v1/agents/custom/api_custom", json={"definition": bad})
        assert mismatch.status_code in (400, 422)

        deleted = client.delete("/api/v1/agents/custom/api_custom")
        assert deleted.status_code == 204
        assert client.get("/api/v1/agents/custom/api_custom").status_code == 404


def test_custom_agent_invalid_definition_rejected(tmp_path: Path) -> None:
    with _build_test_client(tmp_path) as client:
        bad = _definition()
        bad["steps"] = [{"id": "s", "type": "tool", "tool_name": "not_allowed"}]
        resp = client.post("/api/v1/agents/custom", json={"definition": bad})
        assert resp.status_code == 422


def test_custom_agent_run_executes_via_orchestrator(tmp_path: Path) -> None:
    with _build_test_client(tmp_path) as client:
        assert client.post("/api/v1/agents/custom", json={"definition": _definition()}).status_code == 201
        project_id = _create_project(client)

        run = client.post(
            "/api/v1/agents/custom/api_custom/run",
            json={"project_id": project_id, "instruction": "Run checklist", "timeout_seconds": 60},
        )
        assert run.status_code == 200, run.text
        body = run.json()
        assert body["status"] == "completed"
        output = body["agent_outputs"]["api_custom"]
        assert output["status"] == "completed"
        assert output["metadata"]["custom_agent"] is True
        assert "app/main.py" in output["artifacts"]["step_outputs"]["ls"]

        # Registered custom agent is visible in the central registry listing.
        registry = client.get("/api/v1/agents/registry")
        assert any(a["agent_id"] == "api_custom" for a in registry.json())


def test_custom_agent_run_missing_agent_404(tmp_path: Path) -> None:
    with _build_test_client(tmp_path) as client:
        project_id = _create_project(client)
        resp = client.post(
            "/api/v1/agents/custom/ghost/run",
            json={"project_id": project_id, "instruction": "run"},
        )
        assert resp.status_code == 404


def test_custom_agent_requires_approval_pauses_workflow(tmp_path: Path) -> None:
    with _build_test_client(tmp_path) as client:
        gated = _definition("gated_custom", requires_approval=True)
        assert client.post("/api/v1/agents/custom", json={"definition": gated}).status_code == 201
        project_id = _create_project(client)

        run = client.post(
            "/api/v1/agents/custom/gated_custom/run",
            json={"project_id": project_id, "instruction": "run gated", "timeout_seconds": 60},
        )
        assert run.status_code == 200, run.text
        body = run.json()
        # Orchestrator singleton uses MemorySaver: workflow pauses at approval gate.
        assert body["awaiting_approval"] is True
        assert body["status"] == "blocked"
        assert "gated_custom" not in body["agent_outputs"]

        approved = client.post(
            f"/api/v1/agents/approvals/{body['thread_id']}",
            json={"approved": True, "actor": "reviewer"},
        )
        assert approved.status_code == 200
        assert approved.json()["agent_outputs"]["gated_custom"]["status"] == "completed"
