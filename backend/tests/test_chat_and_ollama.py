"""Tests for REQ-06 (multi-turn chat, search, export, isolation) and REQ-43 (Ollama manager)."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from backend.app.core.storage import FileStorageService
from backend.app.database.session import Base, create_db_engine, get_db, get_session_factory
from backend.app.dependencies.services import get_import_manager, get_project_service
from backend.app.main import create_app
from backend.app.projects.service import ProjectService
from backend.app.repository.service import RepositoryImportManager


def _build_client(tmp_path: Path) -> TestClient:
    engine = create_db_engine(f"sqlite:///{tmp_path / 'chat_ollama.sqlite'}")
    Base.metadata.create_all(bind=engine)
    session_factory = get_session_factory(engine)
    storage = FileStorageService(storage_root=tmp_path / "storage")
    isolated_app = create_app()

    def override_db():
        db: Session = session_factory()
        try:
            yield db
        finally:
            db.close()

    isolated_app.dependency_overrides[get_db] = override_db
    isolated_app.dependency_overrides[get_project_service] = lambda: ProjectService(storage)
    isolated_app.dependency_overrides[get_import_manager] = lambda: RepositoryImportManager(
        storage=storage, project_service=ProjectService(storage)
    )
    return TestClient(isolated_app)


def _register_and_login(client: TestClient, email: str, name: str) -> dict[str, str]:
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "StrongPassword123!", "full_name": name},
    )
    if reg.status_code == 201:
        token = reg.json()["access_token"]
    else:
        login = client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": "StrongPassword123!"},
        )
        assert login.status_code == 200
        token = login.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_chat_multiturn_isolation_search_and_export(tmp_path: Path) -> None:
    client = _build_client(tmp_path)
    headers_a = _register_and_login(client, "chat_owner_a@codelens.dev", "Owner A")
    headers_b = _register_and_login(client, "chat_other_b@codelens.dev", "Other B")

    proj_dir = tmp_path / "chat_proj"
    proj_dir.mkdir()
    (proj_dir / "payments.py").write_text(
        "def calculate_tax(amount: float) -> float:\n"
        '    """Calculate 18% GST tax on invoice amount."""\n'
        "    return round(amount * 0.18, 2)\n",
        encoding="utf-8",
    )

    create_resp = client.post(
        "/api/v1/projects",
        json={
            "name": "Chat MultiTurn Project",
            "description": "Test multi-turn chat",
            "source_type": "local_directory",
            "source_path": str(proj_dir),
        },
        headers=headers_a,
    )
    assert create_resp.status_code == 201
    proj_id = create_resp.json()["id"]

    # Copy sample file into resolved project workspace if needed
    ws = Path(create_resp.json()["workspace_path"])
    ws.mkdir(parents=True, exist_ok=True)
    (ws / "payments.py").write_text((proj_dir / "payments.py").read_text(encoding="utf-8"), encoding="utf-8")

    ingest_resp = client.post("/api/v1/knowledge/ingest", json={"project_id": proj_id}, headers=headers_a)
    assert ingest_resp.status_code == 200

    captured_prompts: list[str] = []

    async def _fake_generate(prompt: str, **_kwargs):
        captured_prompts.append(prompt)
        return {"available": True, "provider": "ollama", "text": f"Grounded answer #{len(captured_prompts)}"}

    with patch("agent_engine.model_router.router.ModelRouter.generate", side_effect=_fake_generate):
        # Turn 1
        t1 = client.post(
            "/api/v1/chat/ask",
            json={"project_id": proj_id, "question": "How does calculate_tax compute GST?"},
            headers=headers_a,
        )
        assert t1.status_code == 200
        convo_1 = t1.json()["conversation_id"]
        assert t1.json()["citations"]

        # Turn 2 in same conversation -> prompt must include Conversation History from Turn 1
        t2 = client.post(
            "/api/v1/chat/ask",
            json={
                "project_id": proj_id,
                "question": "What percentage does it use for calculate_tax?",
                "conversation_id": convo_1,
            },
            headers=headers_a,
        )
        assert t2.status_code == 200
        assert t2.json()["conversation_id"] == convo_1
        assert "Conversation History:" in captured_prompts[-1]
        assert "How does calculate_tax compute GST?" in captured_prompts[-1]

        # Separate conversation -> must NOT include Turn 1 from convo_1
        t3 = client.post(
            "/api/v1/chat/ask",
            json={"project_id": proj_id, "question": "Explain payments.py"},
            headers=headers_a,
        )
        assert t3.status_code == 200
        convo_2 = t3.json()["conversation_id"]
        assert convo_2 != convo_1
        assert "How does calculate_tax compute GST?" not in captured_prompts[-1]

    # Whitespace question rejected
    bad_q = client.post(
        "/api/v1/chat/ask",
        json={"project_id": proj_id, "question": "   "},
        headers=headers_a,
    )
    assert bad_q.status_code == 422

    # Missing conversation rejected
    missing_c = client.post(
        "/api/v1/chat/ask",
        json={"project_id": proj_id, "question": "Hello", "conversation_id": "nonexistent_convo"},
        headers=headers_a,
    )
    assert missing_c.status_code == 404

    # Search conversations
    search_resp = client.get(
        f"/api/v1/chat/{proj_id}/conversations/search",
        params={"q": "percentage"},
        headers=headers_a,
    )
    assert search_resp.status_code == 200
    assert len(search_resp.json()) == 1
    assert search_resp.json()[0]["id"] == convo_1

    # Export Markdown & JSON
    exp_md = client.get(
        f"/api/v1/chat/{proj_id}/conversations/{convo_1}/export",
        params={"format": "markdown"},
        headers=headers_a,
    )
    assert exp_md.status_code == 200
    assert "payments.py" in exp_md.text

    exp_json = client.get(
        f"/api/v1/chat/{proj_id}/conversations/{convo_1}/export",
        params={"format": "json"},
        headers=headers_a,
    )
    assert exp_json.status_code == 200
    assert exp_json.json()["id"] == convo_1
    assert len(exp_json.json()["messages"]) == 4

    # Ownership / authorization isolation: User B cannot access User A's project conversations
    denied = client.get(f"/api/v1/chat/{proj_id}/conversations", headers=headers_b)
    assert denied.status_code in {403, 404}


def test_ollama_status_and_pull_streaming(tmp_path: Path) -> None:
    client = _build_client(tmp_path)
    headers = _register_and_login(client, "ollama_tester@codelens.dev", "Ollama Tester")

    # 1. Reachable Ollama status with model metadata
    mock_tags_resp = httpx.Response(
        200,
        json={
            "models": [
                {
                    "name": "llama3.2:latest",
                    "size": 2019393189,
                    "digest": "sha256:abc123",
                    "modified_at": "2026-12-01T10:00:00Z",
                    "details": {"family": "llama", "parameter_size": "3.2B", "quantization_level": "Q4_K_M"},
                }
            ]
        },
    )
    with patch("httpx.AsyncClient.get", new=AsyncMock(return_value=mock_tags_resp)):
        st = client.get("/api/v1/agents/models/ollama/status", headers=headers)
        assert st.status_code == 200
        body = st.json()
        assert body["reachable"] is True
        assert len(body["models"]) == 1
        assert body["models"][0]["name"] == "llama3.2:latest"
        assert body["models"][0]["details"]["parameter_size"] == "3.2B"

    # 2. Unavailable Ollama status
    with patch("httpx.AsyncClient.get", new=AsyncMock(side_effect=httpx.ConnectError("Connection refused"))):
        st_down = client.get("/api/v1/agents/models/ollama/status", headers=headers)
        assert st_down.status_code == 200
        assert st_down.json()["reachable"] is False
        assert st_down.json()["error_type"] == "unreachable"

    # 3. Streaming pull progress events
    class _FakeStreamResp:
        status_code = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

        async def aiter_lines(self):
            yield json.dumps({"status": "pulling manifest"})
            yield json.dumps({"status": "downloading", "digest": "sha256:layer1", "completed": 50, "total": 100})
            yield json.dumps({"status": "success"})

    with patch("httpx.AsyncClient.stream", return_value=_FakeStreamResp()):
        pull_resp = client.post(
            "/api/v1/agents/models/ollama/pull",
            json={"model": "llama3.2"},
            headers=headers,
        )
        assert pull_resp.status_code == 200
        events = [json.loads(line) for line in pull_resp.text.strip().splitlines() if line.strip()]
        assert events[0]["status"] == "pulling manifest"
        assert events[1]["percentage"] == 50.0
        assert events[2]["status"] == "success"

    # 4. Failed pull stream when Ollama is unreachable
    with patch("httpx.AsyncClient.stream", side_effect=httpx.ConnectError("Connection refused")):
        fail_resp = client.post(
            "/api/v1/agents/models/ollama/pull",
            json={"model": "llama3.2"},
            headers=headers,
        )
        assert fail_resp.status_code == 200
        err_events = [json.loads(line) for line in fail_resp.text.strip().splitlines() if line.strip()]
        assert err_events[0]["status"] == "error"
