"""Focused unit tests for provider-specific token usage normalization."""

from __future__ import annotations

from agent_engine.metering.usage import normalize_provider_usage


def test_normalizes_all_supported_provider_formats() -> None:
    ollama = normalize_provider_usage("ollama", {"prompt_eval_count": 12, "eval_count": 8})
    assert (ollama.input_tokens, ollama.output_tokens, ollama.total_tokens, ollama.measured) == (
        12,
        8,
        20,
        True,
    )

    openai = normalize_provider_usage(
        "openai", {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
    )
    assert (openai.input_tokens, openai.output_tokens, openai.total_tokens) == (10, 5, 15)

    groq = normalize_provider_usage("groq", {"prompt_tokens": 20, "completion_tokens": 7})
    assert groq.total_tokens == 27 and groq.measured is True

    anthropic = normalize_provider_usage("anthropic", {"input_tokens": 30, "output_tokens": 11})
    assert (anthropic.input_tokens, anthropic.output_tokens, anthropic.total_tokens) == (
        30,
        11,
        41,
    )

    gemini = normalize_provider_usage(
        "gemini",
        {"promptTokenCount": 40, "candidatesTokenCount": 9, "totalTokenCount": 49},
    )
    assert (gemini.input_tokens, gemini.output_tokens, gemini.total_tokens) == (40, 9, 49)


def test_missing_or_invalid_usage_never_fabricates_counts() -> None:
    assert normalize_provider_usage("openai", {}).measured is False
    assert normalize_provider_usage("openai", None).measured is False
    assert normalize_provider_usage("ollama", {"prompt_eval_count": True}).measured is False
    assert normalize_provider_usage("gemini", {"promptTokenCount": -3}).measured is False
