"""Tests for Project Intelligence evidence discipline and non-speculative discovery."""

from pathlib import Path

from intelligence.service import IntelligenceService
from shared.enums import EvidenceStatus


def test_intelligence_distinguishes_manifest_vs_source_and_avoids_fake_agent_names(tmp_path: Path) -> None:
    # Project has:
    # 1. A class named SupportAgent that is NOT an AI agent framework (must NOT trigger agent detection).
    # 2. openai listed in requirements.txt ONLY, with NO OpenAI client code (must be configuration_confirmed).
    # 3. FastAPI imported and used with @app.get("/ping") (must be source_confirmed).
    (tmp_path / "requirements.txt").write_text("fastapi==0.115.0\nopenai>=1.0.0\n", encoding="utf-8")
    (tmp_path / "app.py").write_text(
        "from fastapi import FastAPI\n"
        "app = FastAPI()\n"
        "@app.get('/ping')\n"
        "def ping():\n"
        "    return {'ok': True}\n\n"
        "class SupportAgent:\n"
        "    def handle(self, ticket_id: str) -> str:\n"
        "        return ticket_id\n",
        encoding="utf-8",
    )

    report = IntelligenceService().analyze_project("proj_intel_01", tmp_path)
    assert report.file_count == 2
    assert any(lang.name == "python" and lang.status == EvidenceStatus.SOURCE_CONFIRMED for lang in report.languages)

    fastapi_match = next(fw for fw in report.frameworks if fw.name == "FastAPI")
    assert fastapi_match.status == EvidenceStatus.SOURCE_CONFIRMED

    openai_match = next(llm for llm in report.llms if llm.name == "OpenAI SDK / Compatible API")
    assert openai_match.status == EvidenceStatus.CONFIGURATION_CONFIRMED

    assert len(report.apis) == 1
    assert "GET /PING" in report.apis[0].name
    # Crucial rule: class SupportAgent must NOT produce a false AI agent detection!
    assert report.agents == []
