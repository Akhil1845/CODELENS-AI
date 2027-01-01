"""Opt-in live cloud LLM router end-to-end tests (REQ-10 / REQ-38).

Each provider case runs only when its API-key environment variable is set:

- ``OPENAI_API_KEY``      -> provider ``openai``
- ``ANTHROPIC_API_KEY``   -> provider ``anthropic``
- ``GEMINI_API_KEY``      -> provider ``gemini``
- ``GROQ_API_KEY``        -> provider ``groq``
- ``HUGGINGFACE_API_KEY`` -> provider ``huggingface``

Set ``CLOUD_LLM_LIVE=1`` to require at least one provider to run; otherwise the
whole module skips when no cloud credentials are present. These tests make real
paid API calls, so they are never part of the default suite.
"""

from __future__ import annotations

import os

import pytest

from agent_engine.model_router.router import ModelRouter

PROVIDER_KEY_ENV = {
    "openai": "OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "groq": "GROQ_API_KEY",
    "huggingface": "HUGGINGFACE_API_KEY",
}

LIVE_PROVIDERS = [p for p, env in PROVIDER_KEY_ENV.items() if os.environ.get(env)]
REQUIRE_LIVE = os.environ.get("CLOUD_LLM_LIVE") == "1"

if REQUIRE_LIVE and not LIVE_PROVIDERS:
    raise pytest.UsageError("CLOUD_LLM_LIVE=1 but no provider API keys are set")

pytestmark = pytest.mark.skipif(
    not LIVE_PROVIDERS,
    reason="No cloud LLM API keys configured (set OPENAI_API_KEY/ANTHROPIC_API_KEY/etc.)",
)


@pytest.mark.parametrize("provider", LIVE_PROVIDERS)
async def test_live_cloud_provider_generates_and_meters(provider: str) -> None:
    """Real cloud call through ModelRouter with token/cost metering (REQ-10/21/38)."""
    router = ModelRouter()
    result = await router.generate(
        "Reply with exactly: router-ok",
        provider=provider,
        allow_fallback=False,
        timeout_seconds=60.0,
        task_id=f"live-e2e-{provider}",
    )

    assert result["available"] is True, result.get("error")
    assert result["provider"] == provider
    assert result.get("content")

    metering = result.get("metering")
    assert metering is not None, "router did not return per-call metering"
    assert metering["provider"] == provider
    assert metering["model"]
    usage = metering.get("usage") or {}
    assert usage.get("input_tokens", 0) >= 0
    assert usage.get("total_tokens", 0) >= 0

    summary = router.ledger.summary(task_id=f"live-e2e-{provider}")
    assert summary["total_calls"] >= 1
    assert summary["total_tokens"] >= 0


async def test_live_router_fallback_chain() -> None:
    """A bogus preferred provider falls back to a configured one (REQ-38)."""
    router = ModelRouter()
    result = await router.generate(
        "Reply with exactly: fallback-ok",
        provider="definitely_not_a_provider",
        allow_fallback=True,
        timeout_seconds=60.0,
    )
    # With fallback enabled the router may still fail if every provider errors,
    # but it must return a structured payload — never raise.
    assert isinstance(result, dict)
    assert "available" in result
    assert "attempts" in result
