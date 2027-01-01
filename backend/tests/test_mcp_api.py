"""API tests for MCP server management and live tool execution (REQ-46)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agent_engine.mcp.registry import get_mcp_registry
from backend.app.core.storage import FileStorageService
from backend.app.database.session import Base, create_db_engine, get_db, get_session_factory
from backend.app.dependencies.services import get_import_manager, get_project_service
from backend.app.main import create_app
from backend.app.projects.service import ProjectService
from backend.app.repository.service import RepositoryImportManager

FIXTURE = str(Path(__file__).parents[2] / "agent_engine" / "tests" / "fixtures" / "stdio_mcp_server.py")


@pytest.fixture(autouse=True)
def _clean_mcp_registry() -> None:
    registry = get_mcp_registry()
    for server in registry.list_servers():
        registry.unregister_server(server.name)
    yield
    for server in registry.list_servers():
        registry.unregister_server(server.name)


def _client(tmp_path: Path) -> TestClient:
    engine = create_db_engine(f"sqlite:///{tmp_path / 'mcp.sqlite'}")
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


def _stdio_config() -> dict:
    return {
        "name": "fixture",
        "transport": "stdio",
        "command": [sys.executable, FIXTURE],
        "timeout_seconds": 10.0,
    }


def test_mcp_server_registration_and_live_stdio_execution(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        assert client.get("/api/v1/agents/mcp/servers").json() == []

        reg = client.post("/api/v1/agents/mcp/servers", json={"config": _stdio_config()})
        assert reg.status_code == 201, reg.text
        assert [s["name"] for s in client.get("/api/v1/agents/mcp/servers").json()] == ["fixture"]

        # Live tool discovery spawns the real fixture subprocess.
        tools = client.get("/api/v1/agents/mcp/servers/fixture/tools")
        assert tools.status_code == 200, tools.text
        names = {t["name"] for t in tools.json()}
        assert {"echo", "add", "fail", "sleep"} <= names

        # Live tool call over stdio JSON-RPC.
        call = client.post(
            "/api/v1/agents/mcp/servers/fixture/tools/call",
            json={"tool_name": "add", "arguments": {"a": 20, "b": 22}},
        )
        assert call.status_code == 200, call.text
        result = call.json()
        assert result["ok"] is True
        assert result["structured_content"] == {"sum": 42.0}

        failed = client.post(
            "/api/v1/agents/mcp/servers/fixture/tools/call",
            json={"tool_name": "fail", "arguments": {}},
        )
        assert failed.status_code == 200
        assert failed.json()["ok"] is False
        assert failed.json()["is_error"] is True

        # Allowlist enforcement: 'sleep' is fine, unknown tool errors honestly.
        denied = client.post(
            "/api/v1/agents/mcp/servers/fixture/tools/call",
            json={"tool_name": "nonexistent", "arguments": {}},
        )
        assert denied.status_code == 200
        assert denied.json()["ok"] is False

        assert client.delete("/api/v1/agents/mcp/servers/fixture").status_code == 204
        assert client.get("/api/v1/agents/mcp/servers").json() == []


def test_mcp_unknown_server_returns_404(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        resp = client.get("/api/v1/agents/mcp/servers/ghost/tools")
        assert resp.status_code == 404
        resp = client.post(
            "/api/v1/agents/mcp/servers/ghost/tools/call",
            json={"tool_name": "x", "arguments": {}},
        )
        assert resp.status_code == 404
        assert client.delete("/api/v1/agents/mcp/servers/ghost").status_code == 404


def test_mcp_invalid_config_rejected(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        bad = {"name": "bad", "transport": "stdio"}  # missing command
        resp = client.post("/api/v1/agents/mcp/servers", json={"config": bad})
        assert resp.status_code == 422
