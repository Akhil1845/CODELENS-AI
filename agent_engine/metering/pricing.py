"""Model pricing catalog and cost calculation helpers for real provider metering."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

PricingSource = Literal["local_free", "catalog", "override"]


class ModelPricing(BaseModel):
    """Per-1M-token USD pricing for a provider/model pair."""

    input_per_1m_usd: float = Field(ge=0.0)
    output_per_1m_usd: float = Field(ge=0.0)
    source: PricingSource = "catalog"


# Public standard list prices (USD per 1M tokens) as reference defaults.
# Override via resolve_model_pricing(..., overrides=...) when contracts differ.
# Providers/models absent from this catalog return None (never fabricated).
DEFAULT_PRICING_CATALOG: dict[tuple[str, str], ModelPricing] = {
    ("openai", "gpt-4o-mini"): ModelPricing(input_per_1m_usd=0.15, output_per_1m_usd=0.60),
    ("openai", "gpt-4o"): ModelPricing(input_per_1m_usd=2.50, output_per_1m_usd=10.00),
    ("anthropic", "claude-3-5-sonnet-latest"): ModelPricing(
        input_per_1m_usd=3.00, output_per_1m_usd=15.00
    ),
    ("anthropic", "claude-3-5-haiku-latest"): ModelPricing(
        input_per_1m_usd=0.80, output_per_1m_usd=4.00
    ),
    ("gemini", "gemini-2.0-flash"): ModelPricing(input_per_1m_usd=0.10, output_per_1m_usd=0.40),
    ("gemini", "gemini-1.5-pro"): ModelPricing(input_per_1m_usd=1.25, output_per_1m_usd=5.00),
    ("groq", "llama-3.1-8b-instant"): ModelPricing(input_per_1m_usd=0.05, output_per_1m_usd=0.08),
    ("groq", "llama-3.3-70b-versatile"): ModelPricing(
        input_per_1m_usd=0.59, output_per_1m_usd=0.79
    ),
}

_LOCAL_FREE_PROVIDERS: frozenset[str] = frozenset({"ollama"})
_LOCAL_FREE_PRICING = ModelPricing(
    input_per_1m_usd=0.0,
    output_per_1m_usd=0.0,
    source="local_free",
)


def resolve_model_pricing(
    provider: str,
    model: str | None,
    *,
    overrides: dict[tuple[str, str], ModelPricing] | None = None,
) -> ModelPricing | None:
    """Resolve pricing for ``(provider, model)`` or return ``None`` if unknown."""
    prov = provider.strip().lower()
    mdl = (model or "").strip()

    if overrides and (prov, mdl) in overrides:
        return overrides[(prov, mdl)]
    if prov in _LOCAL_FREE_PROVIDERS:
        return _LOCAL_FREE_PRICING
    if (prov, mdl) in DEFAULT_PRICING_CATALOG:
        return DEFAULT_PRICING_CATALOG[(prov, mdl)]
    # Match versioned suffixes like "gpt-4o-mini-2024-07-18" against base model names.
    for (cat_prov, cat_model), pricing in DEFAULT_PRICING_CATALOG.items():
        if cat_prov == prov and mdl.startswith(f"{cat_model}-"):
            return pricing
    return None


def estimate_cost_usd(
    pricing: ModelPricing | None,
    input_tokens: int,
    output_tokens: int,
) -> float | None:
    """Compute exact USD cost from token counts and pricing, or ``None`` if unpriced."""
    if pricing is None:
        return None
    cost = (
        max(0, input_tokens) * pricing.input_per_1m_usd
        + max(0, output_tokens) * pricing.output_per_1m_usd
    ) / 1_000_000.0
    return round(cost, 8)
