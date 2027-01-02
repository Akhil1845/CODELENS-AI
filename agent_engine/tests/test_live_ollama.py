"""Opt-in live check against a real Ollama model. Set OLLAMA_LIVE_MODEL (e.g. qwen2.5:0.5b)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from agent_engine.model_router.router import ModelRouter
from agent_engine.orchestrator.graph import CentralOrchestrator
from shared.enums import AgentStatus

LIVE_MODEL = os.environ.get("OLLAMA_LIVE_MODEL", "")

pytestmark = pytest.mark.skipif(not LIVE_MODEL, reason="OLLAMA_LIVE_MODEL not set")


async def test_live_ollama_generation_returns_real_text() -> None:
    result = await ModelRouter().generate(
        "Reply with the single word: pong",
        provider="ollama",
        model=LIVE_MODEL,
        timeout_seconds=180,
    )
    payload = result if isinstance(result, dict) else result.model_dump(mode="json")
    assert payload["available"] is True, payload
    assert payload["provider"] == "ollama"
    assert payload["text"].strip()


async def test_live_documentation_workflow_is_synthesized_by_ollama(tmp_path: Path) -> None:
    (tmp_path / "main.py").write_text(
        "from fastapi import FastAPI\n\napp = FastAPI()\n\n\n@app.get('/health')\n"
        "def health():\n    return {'ok': True}\n",
        encoding="utf-8",
    )
    result = await CentralOrchestrator().execute(
        project_id="live_ollama",
        project_path=str(tmp_path),
        instruction="Write a README",
        workflow_name="documentation",
        provider="ollama",
        model=LIVE_MODEL,
        parameters={"doc_type": "readme", "timeout_seconds": 240},
        default_timeout_seconds=300,
    )
    doc = result["agent_outputs"]["documentation"]
    assert doc["status"] == AgentStatus.COMPLETED.value, doc["errors"]
    assert doc["artifacts"]["llm_synthesized"] is True
    assert doc["metadata"]["llm_provider"] == "ollama"
    assert doc["artifacts"]["documentation_markdown"].strip()
