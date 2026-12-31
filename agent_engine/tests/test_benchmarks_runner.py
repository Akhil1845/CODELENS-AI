"""Unit tests for run_benchmark, fallback isolation, and report rendering."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from agent_engine.benchmarks.models import BenchmarkCase, ModelTarget
from agent_engine.benchmarks.report import render_benchmark_markdown, write_benchmark_report
from agent_engine.benchmarks.runner import run_benchmark
from agent_engine.model_router.router import ModelRouter
from agent_engine.providers.base import LLMProviderAdapter, build_error_response


class _StaticAdapter(LLMProviderAdapter):
    def __init__(self, name: str, default_model: str, text: str | None = None) -> None:
        self._name = name
        self._model = default_model
        self._text = text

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
        mdl = model or self._model
        if self._text is None:
            return build_error_response(
                provider=self._name,
                model=mdl,
                error="model down",
                error_type="unreachable",
            )
        return {
            "available": True,
            "provider": self._name,
            "model": mdl,
            "text": self._text,
            "usage": {"prompt_tokens": 100, "completion_tokens": 50},
        }


async def test_run_benchmark_isolates_failures_and_writes_reports(tmp_path: Path) -> None:
    good = _StaticAdapter("openai", "gpt-4o-mini", text="def add(a, b): return a + b")
    down = _StaticAdapter("ollama", "missing:tag", text=None)
    router = ModelRouter(adapters=[down, good], default_provider="ollama")

    cases = [
        BenchmarkCase(
            id="add_fn",
            category="code",
            prompt="write add",
            expected_substrings=["def add", "return"],
        )
    ]
    report = await run_benchmark(
        router,
        [ModelTarget(provider="openai", model="gpt-4o-mini"), ModelTarget(provider="ollama", model="missing:tag")],
        cases,
        suite_name="unit_suite",
    )
    by_prov = {s.provider: s for s in report.summaries}
    assert by_prov["openai"].cases_passed == 1
    assert by_prov["openai"].total_tokens == 150
    assert by_prov["openai"].total_cost_usd > 0.0
    # Must NOT fall back to openai when benchmarking ollama.
    assert by_prov["ollama"].cases_available == 0
    assert by_prov["ollama"].cases_passed == 0

    md = render_benchmark_markdown(report)
    assert "unit_suite" in md and "missing:tag" in md and "unreachable" in md
    json_path, md_path = write_benchmark_report(report, tmp_path)
    assert json_path.is_file() and md_path.is_file()
