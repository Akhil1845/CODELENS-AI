"""Tests for agent-engine environment settings."""

from __future__ import annotations

from pathlib import Path

import pytest

from agent_engine.settings import AgentEngineSettings


def test_agent_settings_defaults_and_empty_values(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AGENT_DEFAULT_TIMEOUT_SECONDS", "")
    monkeypatch.setenv("GROQ_API_KEY", "")
    settings = AgentEngineSettings()
    assert settings.agent_default_timeout_seconds is None
    assert settings.groq_api_key == ""
    assert settings.llm_offline_only is False


def test_agent_settings_read_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AGENT_MAX_RETRIES", "2")
    monkeypatch.setenv("AGENT_DEFAULT_TIMEOUT_SECONDS", "45")
    monkeypatch.setenv("LLM_ROUTE_CODE", "groq:llama-3.3-70b-versatile")
    monkeypatch.setenv("LLM_OFFLINE_ONLY", "true")
    settings = AgentEngineSettings()
    assert settings.agent_max_retries == 2
    assert settings.agent_default_timeout_seconds == 45.0
    assert settings.llm_route_code == "groq:llama-3.3-70b-versatile"
    assert settings.llm_offline_only is True
