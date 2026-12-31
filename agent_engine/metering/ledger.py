"""Thread-safe bounded usage and cost ledger for LLM provider calls."""

from __future__ import annotations

import threading
from collections import deque
from typing import Any

from pydantic import BaseModel, Field

from agent_engine.metering.pricing import ModelPricing, estimate_cost_usd, resolve_model_pricing
from agent_engine.metering.usage import TokenUsage, normalize_provider_usage
from agent_engine.observability import utc_iso_now


class UsageRecord(BaseModel):
    """Single metered LLM invocation entry."""

    timestamp: str = Field(default_factory=utc_iso_now)
    provider: str
    model: str
    task_type: str | None = None
    project_id: str | None = None
    task_id: str | None = None
    usage: TokenUsage
    cost_usd: float | None = None
    pricing_source: str | None = None
    latency_ms: float = 0.0


class UsageLedger:
    """In-memory bounded ledger aggregating real tokens and USD costs per provider/model."""

    def __init__(
        self,
        *,
        max_records: int = 1000,
        pricing_overrides: dict[tuple[str, str], ModelPricing] | None = None,
    ) -> None:
        self._records: deque[UsageRecord] = deque(maxlen=max(1, max_records))
        self._pricing_overrides = pricing_overrides
        self._lock = threading.Lock()

    def record(
        self,
        *,
        provider: str,
        model: str | None,
        raw_usage: Any,
        latency_ms: float = 0.0,
        task_type: str | None = None,
        project_id: str | None = None,
        task_id: str | None = None,
    ) -> UsageRecord:
        prov = provider.strip().lower()
        mdl = (model or "").strip()
        usage = normalize_provider_usage(prov, raw_usage)
        pricing = resolve_model_pricing(prov, mdl, overrides=self._pricing_overrides)
        cost = (
            estimate_cost_usd(pricing, usage.input_tokens, usage.output_tokens)
            if usage.measured
            else None
        )
        entry = UsageRecord(
            provider=prov,
            model=mdl,
            task_type=task_type,
            project_id=project_id,
            task_id=task_id,
            usage=usage,
            cost_usd=cost,
            pricing_source=pricing.source if pricing is not None else None,
            latency_ms=round(max(0.0, latency_ms), 2),
        )
        with self._lock:
            self._records.append(entry)
        return entry

    def records(
        self, *, project_id: str | None = None, task_id: str | None = None
    ) -> list[UsageRecord]:
        with self._lock:
            items = list(self._records)
        if project_id is not None:
            items = [r for r in items if r.project_id == project_id]
        if task_id is not None:
            items = [r for r in items if r.task_id == task_id]
        return items

    def summary(
        self, *, project_id: str | None = None, task_id: str | None = None
    ) -> dict[str, Any]:
        items = self.records(project_id=project_id, task_id=task_id)
        by_provider: dict[str, dict[str, Any]] = {}
        total_in = 0
        total_out = 0
        total_tok = 0
        total_cost = 0.0
        measured_calls = 0
        unmeasured_calls = 0
        unpriced_calls = 0

        for r in items:
            bucket = by_provider.setdefault(
                r.provider,
                {
                    "calls": 0,
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "total_tokens": 0,
                    "cost_usd": 0.0,
                    "measured_calls": 0,
                    "unpriced_calls": 0,
                },
            )
            bucket["calls"] += 1
            if r.usage.measured:
                measured_calls += 1
                bucket["measured_calls"] += 1
                total_in += r.usage.input_tokens
                total_out += r.usage.output_tokens
                total_tok += r.usage.total_tokens
                bucket["input_tokens"] += r.usage.input_tokens
                bucket["output_tokens"] += r.usage.output_tokens
                bucket["total_tokens"] += r.usage.total_tokens
            else:
                unmeasured_calls += 1
            if r.cost_usd is not None:
                total_cost += r.cost_usd
                bucket["cost_usd"] = round(bucket["cost_usd"] + r.cost_usd, 8)
            else:
                unpriced_calls += 1
                bucket["unpriced_calls"] += 1

        return {
            "total_calls": len(items),
            "measured_calls": measured_calls,
            "unmeasured_calls": unmeasured_calls,
            "unpriced_calls": unpriced_calls,
            "total_input_tokens": total_in,
            "total_output_tokens": total_out,
            "total_tokens": total_tok,
            "total_cost_usd": round(total_cost, 8),
            "by_provider": by_provider,
        }

    def clear(self) -> None:
        with self._lock:
            self._records.clear()
