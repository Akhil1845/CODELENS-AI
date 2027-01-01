"""End-to-end API + OpenAPI + LangGraph workflow smoke verification."""


from fastapi.testclient import TestClient

from backend.app.main import create_app


def test_openapi_schema_exposes_all_core_routes() -> None:
    app = create_app()
    with TestClient(app) as client:
        resp = client.get("/api/v1/openapi.json")
        assert resp.status_code == 200
        paths = resp.json()["paths"]
        expected = {
            "/api/v1/health",
            "/api/v1/auth/register",
            "/api/v1/auth/login",
            "/api/v1/projects",
            "/api/v1/projects/import",
            "/api/v1/intelligence/analyze",
            "/api/v1/knowledge/ingest",
            "/api/v1/knowledge/retrieve",
            "/api/v1/chat/ask",
            "/api/v1/agents/registry",
            "/api/v1/agents/run",
            "/api/v1/agents/custom",
            "/api/v1/code/analyze",
            "/api/v1/code/execute",
            "/api/v1/security/scan",
            "/api/v1/testing/run",
            "/api/v1/deployment/prepare",
        }
        assert expected.issubset(set(paths.keys()))


def test_agent_registry_endpoint_populated_on_startup() -> None:
    app = create_app()
    with TestClient(app) as client:
        resp = client.get("/api/v1/agents/registry")
        assert resp.status_code == 200
        agents = resp.json()
        # 15 built-in specialists plus any custom agents registered at runtime (REQ-47).
        assert len(agents) >= 15
        ids = {a["agent_id"] for a in agents}
        assert {"project_analysis", "rag_discovery", "code_analysis", "security", "devops"}.issubset(ids)
