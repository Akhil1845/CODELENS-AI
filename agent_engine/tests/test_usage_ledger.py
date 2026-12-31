"""Focused unit tests for UsageLedger aggregation and ModelRouter metering."""

from __future__ import annotations

from typing import Any

from agent_engine.metering.ledger import UsageLedger
from agent_engine.model_router.router import ModelRouter
from agent_engine.providers.base import LLMProviderAdapter


class _MeteredProvider(LLMProviderAdapter):
    def __init__(self, name: str, model: str, usage: dict[str, Any]) -> None:
        self._name = name
        self._model = model
        self._usage = usage

    @property
    def provider_name(self) -> str:
        return self._name

    @property
    def default_model(self) -> str:
        return self._model

    def is_configured(self) -> bool:
        return True

    async def check_availability(self) -> dict[str, Any]:
        return {"provider": self._name, "configured": True, "reachable": None}

    async def generate(
        self,
        prompt: str,
        *,
        system_prompt: str | None = None,
        model: str | None = None,
        temperature: float = 0.1,
        timeout_seconds: float = 30.0,
    ) -> dict[str, Any]:
        return {
            "available": True,
            "provider": self._name,
            "model": model or self._model,
            "text": "ok",
            "usage": self._usage,
        }


def test_ledger_aggregates_by_project_and_task() -> None:
    ledger = UsageLedger()
    ledger.record(
        provider="openai",
        model="gpt-4o-mini",
        raw_usage={"prompt_tokens": 1_000_000, "completion_tokens": 0},
        project_id="p1",
        task_id="t1",
    )
    ledger.record(
        provider="ollama",
        model="qwen2.5:3b",
        raw_usage={"prompt_eval_count": 50, "eval_count": 25},
        project_id="p1",
        task_id="t2",
    )
    ledger.record(
        provider="huggingface",
        model="unknown/model",
        raw_usage={},
        project_id="p2",
        task_id="t3",
    )

    p1 = ledger.summary(project_id="p1")
    assert p1["total_calls"] == 2
    assert p1["measured_calls"] == 2
    assert p1["total_tokens"] == 1_000_075
    assert p1["total_cost_usd"] == 0.15

    t1 = ledger.summary(task_id="t1")
    assert t1["total_calls"] == 1
    assert t1["total_cost_usd"] == 0.15

    all_sum = ledger.summary()
    assert all_sum["unmeasured_calls"] == 1
    assert all_sum["unpriced_calls"] == 1


async def test_model_router_records_metering_and_exposes_usage_summary() -> None:
    openai = _MeteredProvider(
        "openai", "gpt-4o-mini", {"prompt_tokens": 1000, "completion_tokens": 500}
    )
    router = ModelRouter(adapters=[openai], default_provider="openai")
    res = await router.generate(
        "hello", project_id="proj_m", task_id="task_m", task_type="documentation"
    )
    assert res["metering"]["usage"]["total_tokens"] == 1500
    assert res["metering"]["cost_usd"] == 0.00045
    assert res["metering"]["project_id"] == "proj_m"
    assert res["metering"]["task_id"] == "task_m"

    avail = await router.check_availability()
    assert avail["usage_summary"]["total_calls"] == 1
    assert avail["usage_summary"]["total_tokens"] == 1500
