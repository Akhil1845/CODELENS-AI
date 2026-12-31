"""Normalize provider-specific usage payloads into standard TokenUsage records."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class TokenUsage(BaseModel):
    """Measured token counts returned by an LLM provider."""

    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)
    measured: bool = False


def _non_neg_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int) and value >= 0:
        return value
    return None


def normalize_provider_usage(provider: str, raw_usage: Any) -> TokenUsage:
    """Extract real token usage from Ollama, OpenAI-compatible, Anthropic, or Gemini payloads.

    Returns ``TokenUsage(measured=False)`` when no recognizable usage fields exist.
    Never invents or estimates token counts.
    """
    if not isinstance(raw_usage, dict) or not raw_usage:
        return TokenUsage(measured=False)

    prov = provider.strip().lower()
    in_tok: int | None = None
    out_tok: int | None = None
    total_tok: int | None = None

    if prov == "ollama":
        in_tok = _non_neg_int(raw_usage.get("prompt_eval_count"))
        out_tok = _non_neg_int(raw_usage.get("eval_count"))
    elif prov == "anthropic":
        in_tok = _non_neg_int(raw_usage.get("input_tokens"))
        out_tok = _non_neg_int(raw_usage.get("output_tokens"))
    elif prov == "gemini":
        in_tok = _non_neg_int(raw_usage.get("promptTokenCount"))
        out_tok = _non_neg_int(raw_usage.get("candidatesTokenCount"))
        total_tok = _non_neg_int(raw_usage.get("totalTokenCount"))
    else:
        # OpenAI-compatible providers (openai, groq, huggingface, custom adapters).
        in_tok = _non_neg_int(raw_usage.get("prompt_tokens"))
        out_tok = _non_neg_int(raw_usage.get("completion_tokens"))
        total_tok = _non_neg_int(raw_usage.get("total_tokens"))

    if in_tok is None and out_tok is None and total_tok is None:
        return TokenUsage(measured=False)

    final_in = in_tok or 0
    final_out = out_tok or 0
    final_total = total_tok if total_tok is not None else final_in + final_out
    return TokenUsage(
        input_tokens=final_in,
        output_tokens=final_out,
        total_tokens=final_total,
        measured=True,
    )
