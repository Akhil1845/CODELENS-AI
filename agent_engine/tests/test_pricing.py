"""Focused unit tests for model pricing catalog and USD cost estimation."""

from __future__ import annotations

from agent_engine.metering.pricing import (
    ModelPricing,
    estimate_cost_usd,
    resolve_model_pricing,
)


def test_ollama_resolves_as_local_free() -> None:
    pricing = resolve_model_pricing("ollama", "qwen2.5:3b")
    assert pricing is not None
    assert pricing.source == "local_free"
    assert estimate_cost_usd(pricing, 1000, 500) == 0.0


def test_catalog_exact_and_versioned_prefix_matching() -> None:
    exact = resolve_model_pricing("openai", "gpt-4o-mini")
    assert exact is not None
    assert estimate_cost_usd(exact, 1_000_000, 1_000_000) == 0.75

    prefixed = resolve_model_pricing("openai", "gpt-4o-mini-2024-07-18")
    assert prefixed == exact


def test_unknown_model_returns_none_and_override_applies() -> None:
    assert resolve_model_pricing("huggingface", "some/custom-model") is None
    assert estimate_cost_usd(None, 500, 500) is None

    override = {
        ("huggingface", "some/custom-model"): ModelPricing(
            input_per_1m_usd=1.0, output_per_1m_usd=2.0, source="override"
        )
    }
    resolved = resolve_model_pricing("huggingface", "some/custom-model", overrides=override)
    assert resolved is not None
    assert estimate_cost_usd(resolved, 500_000, 250_000) == 1.0
