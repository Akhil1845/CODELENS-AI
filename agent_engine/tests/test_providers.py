"""Focused unit tests for Ollama and cloud LLM provider HTTP handling."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from agent_engine.providers.cloud import (
    AnthropicAdapter,
    GeminiAdapter,
    GroqAdapter,
    HuggingFaceAdapter,
    OpenAICompatibleAdapter,
)
from agent_engine.providers.ollama import OllamaProviderAdapter


class _MockResponse:
    def __init__(self, status_code: int, payload: Any = None, text: str = "") -> None:
        self.status_code = status_code
        self._payload = payload
        self.text = text

    def json(self) -> Any:
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


def _patch_async_client(monkeypatch: pytest.MonkeyPatch, response: _MockResponse) -> None:
    class _Client:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> _Client:
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def get(self, *args: Any, **kwargs: Any) -> _MockResponse:
            return response

        async def post(self, *args: Any, **kwargs: Any) -> _MockResponse:
            return response

    monkeypatch.setattr(httpx, "AsyncClient", _Client)


async def test_ollama_success_missing_model_and_invalid_payload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    adapter = OllamaProviderAdapter(base_url="http://localhost:11434", default_model="llama3.2")

    _patch_async_client(
        monkeypatch,
        _MockResponse(200, {"models": [{"name": "llama3.2:latest"}]}),
    )
    avail = await adapter.check_availability()
    assert avail["reachable"] is True
    assert avail["available_models"] == ["llama3.2:latest"]

    _patch_async_client(
        monkeypatch,
        _MockResponse(
            200,
            {"message": {"content": "hello"}, "prompt_eval_count": 4, "eval_count": 2},
        ),
    )
    ok = await adapter.generate("hi")
    assert ok["available"] is True
    assert ok["text"] == "hello"
    assert ok["usage"]["eval_count"] == 2

    _patch_async_client(monkeypatch, _MockResponse(404, text="model 'bad' not found"))
    missing = await adapter.generate("hi", model="bad")
    assert missing["available"] is False
    assert missing["error_type"] == "model_unavailable"

    _patch_async_client(monkeypatch, _MockResponse(200, {"unexpected": True}))
    invalid = await adapter.generate("hi")
    assert invalid["available"] is False
    assert invalid["error_type"] == "invalid_response"


async def test_openai_anthropic_gemini_success_and_error_classification(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    openai = OpenAICompatibleAdapter(api_key="dummy-key", default_model="gpt-4o-mini")
    _patch_async_client(
        monkeypatch,
        _MockResponse(
            200,
            {"choices": [{"message": {"content": "openai-ok"}}], "usage": {"total_tokens": 5}},
        ),
    )
    res_o = await openai.generate("hi")
    assert res_o["available"] is True
    assert res_o["text"] == "openai-ok"

    _patch_async_client(monkeypatch, _MockResponse(500, text="server error"))
    err_o = await openai.generate("hi")
    assert err_o["available"] is False
    assert err_o["error_type"] == "http_error"
    assert "dummy-key" not in err_o["error"]

    anthropic = AnthropicAdapter(api_key="dummy-ant", default_model="claude-test")
    _patch_async_client(
        monkeypatch,
        _MockResponse(
            200,
            {"content": [{"type": "text", "text": "anthropic-ok"}], "usage": {"input_tokens": 3}},
        ),
    )
    res_a = await anthropic.generate("hi", system_prompt="sys")
    assert res_a["available"] is True
    assert res_a["text"] == "anthropic-ok"

    _patch_async_client(monkeypatch, _MockResponse(404, text="model_not_found"))
    err_a = await anthropic.generate("hi")
    assert err_a["available"] is False
    assert err_a["error_type"] == "model_unavailable"
    assert "dummy-ant" not in err_a["error"]

    gemini = GeminiAdapter(api_key="dummy-gem", default_model="gemini-test")
    _patch_async_client(
        monkeypatch,
        _MockResponse(
            200,
            {
                "candidates": [{"content": {"parts": [{"text": "gemini-ok"}]}}],
                "usageMetadata": {"totalTokenCount": 7},
            },
        ),
    )
    res_g = await gemini.generate("hi")
    assert res_g["available"] is True
    assert res_g["text"] == "gemini-ok"

    _patch_async_client(monkeypatch, _MockResponse(200, ValueError("bad json")))
    err_g = await gemini.generate("hi")
    assert err_g["available"] is False
    assert err_g["error_type"] == "invalid_response"
    assert "dummy-gem" not in err_g["error"]


@pytest.mark.parametrize(
    ("adapter_cls", "provider", "label", "env_name"),
    [
        (GroqAdapter, "groq", "Groq", "GROQ_API_KEY"),
        (HuggingFaceAdapter, "huggingface", "Hugging Face", "HUGGINGFACE_API_KEY"),
    ],
)
async def test_openai_compatible_vendor_adapters(
    monkeypatch: pytest.MonkeyPatch,
    adapter_cls: type[OpenAICompatibleAdapter],
    provider: str,
    label: str,
    env_name: str,
) -> None:
    missing = adapter_cls(api_key="", default_model="m")
    assert missing.provider_name == provider
    not_configured = await missing.generate("hi")
    assert not_configured["available"] is False
    assert not_configured["error_type"] == "not_configured"
    assert env_name in not_configured["error"]

    adapter = adapter_cls(api_key="dummy-vendor-key", base_url="https://example.test/v1/")
    _patch_async_client(
        monkeypatch,
        _MockResponse(200, {"choices": [{"message": {"content": f"{provider}-ok"}}]}),
    )
    ok = await adapter.generate("hi", model="vendor-model")
    assert ok["available"] is True
    assert ok["provider"] == provider
    assert ok["model"] == "vendor-model"
    assert ok["text"] == f"{provider}-ok"

    _patch_async_client(monkeypatch, _MockResponse(404, text="model_not_found"))
    err = await adapter.generate("hi", model="vendor-model")
    assert err["error_type"] == "model_unavailable"
    assert err["error"].startswith(f"{label} HTTP 404")
    assert "dummy-vendor-key" not in err["error"]
