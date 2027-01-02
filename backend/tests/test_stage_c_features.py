"""Tests for Stage C: Java/C/C++ tracing, PDF/DOCX RAG parsing, Architecture Graph, Ollama, & Agent Observability."""

from __future__ import annotations

import os
import zipfile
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
from code_engine.traces.compiled_tracer import (
    build_c_or_cpp_trace_harness,
    build_java_trace_harness,
    parse_compiled_trace_stderr,
)
from knowledge_engine.ingestion.document_loader import extract_docx_text, extract_pdf_text


def _build_client(tmp_path: Path) -> TestClient:
    storage_root = tmp_path / "storage"
    os.environ["STORAGE_ROOT"] = str(storage_root)
    get_settings.cache_clear()
    engine = create_db_engine(f"sqlite:///{tmp_path / 'stage_c.sqlite'}")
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
    return TestClient(app)


def test_java_c_cpp_trace_harnesses_and_parser() -> None:
    c_src = "int main(void) {\n  int x = 1;\n  return x;\n}\n"
    c_harness = build_c_or_cpp_trace_harness(c_src, cpp=False)
    assert "_cl_step(2" in c_harness
    assert "_cl_step(3" in c_harness

    cpp_harness = build_c_or_cpp_trace_harness(c_src, cpp=True)
    assert "#include <cstdio>" in cpp_harness

    java_src = "public class Main {\n  public static void main(String[] args) {\n    int x = 1;\n  }\n}\n"
    java_harness = build_java_trace_harness(java_src)
    assert "_clStep(3" in java_harness

    steps, clean_err = parse_compiled_trace_stderr("__CL_TRACE__|2|main\n__CL_TRACE__|3|main\nwarn line")
    assert len(steps) == 2
    assert steps[0]["line"] == 2 and steps[0]["function"] == "main"
    assert clean_err == "warn line"


def test_pdf_and_docx_extraction_and_corrupt_handling(tmp_path: Path) -> None:
    # Valid minimal DOCX
    docx_path = tmp_path / "spec.docx"
    with zipfile.ZipFile(docx_path, "w") as zf:
        zf.writestr(
            "word/document.xml",
            '<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:body><w:p><w:r><w:t>CodeLens Architecture Spec</w:t></w:r></w:p></w:body></w:document>",
        )
    assert "CodeLens Architecture Spec" in extract_docx_text(docx_path)

    # Corrupt DOCX safely returns empty string
    bad_docx = tmp_path / "corrupt.docx"
    bad_docx.write_bytes(b"not-a-zip")
    assert extract_docx_text(bad_docx) == ""

    # Minimal uncompressed PDF
    pdf_path = tmp_path / "guide.pdf"
    pdf_path.write_bytes(b"%PDF-1.4\nstream\n(Hello CodeLens PDF) Tj\nendstream\n")
    assert "Hello CodeLens PDF" in extract_pdf_text(pdf_path)

    bad_pdf = tmp_path / "bad.pdf"
    bad_pdf.write_bytes(b"not-a-pdf")
    assert extract_pdf_text(bad_pdf) == ""


def test_architecture_graph_ollama_memory_and_agent_observability(tmp_path: Path) -> None:
    client = _build_client(tmp_path)
    with client:
        reg = client.post(
            "/api/v1/auth/register",
            json={
                "email": "stagec@codelens.local",
                "full_name": "Stage C",
                "password": "StrongPassword123!",
            },
        )
        assert reg.status_code == 201
        headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
        client.cookies.clear()

        proj = client.post(
            "/api/v1/projects",
            json={"name": "StageC Demo", "description": "Arch & Obs test"},
            headers=headers,
        )
        assert proj.status_code == 201
        pid = proj.json()["id"]

        graph = client.post(
            "/api/v1/intelligence/architecture-graph",
            json={"project_id": pid},
            headers=headers,
        )
        assert graph.status_code == 200
        assert "flowchart LR" in graph.json()["mermaid"]

        ollama = client.get("/api/v1/knowledge/ollama/models", headers=headers)
        assert ollama.status_code == 200
        assert "online" in ollama.json()

        mem = client.get(f"/api/v1/knowledge/memory/{pid}", headers=headers)
        assert mem.status_code == 200
        assert mem.json()["project_id"] == pid

        obs = client.get(f"/api/v1/agents/observability/{pid}", headers=headers)
        assert obs.status_code == 200
        assert obs.json()["project_id"] == pid

        mcp = client.post(
            "/api/v1/agents/mcp/servers",
            json={
                "name": "github-mcp",
                "transport": "stdio",
                "endpoint_or_command": "npx @modelcontextprotocol/server-github",
                "requires_approval": True,
            },
            headers=headers,
        )
        assert mcp.status_code == 201
        assert mcp.json()["requires_approval"] is True
