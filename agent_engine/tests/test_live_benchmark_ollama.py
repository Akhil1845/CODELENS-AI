"""Opt-in live multi-model benchmark against local Ollama models."""

from __future__ import annotations

import os

import pytest

from agent_engine.benchmarks.models import ModelTarget
from agent_engine.benchmarks.runner import run_benchmark
from agent_engine.benchmarks.suite import DEFAULT_BENCHMARK_CASES
from agent_engine.model_router.router import ModelRouter

MODELS_ENV = os.environ.get("OLLAMA_BENCH_MODELS", "")
pytestmark = pytest.mark.skipif(not MODELS_ENV, reason="OLLAMA_BENCH_MODELS not set")


async def test_live_ollama_multi_model_benchmark() -> None:
    targets = [
        ModelTarget(provider="ollama", model=name.strip())
        for name in MODELS_ENV.split(",")
        if name.strip()
    ]
    report = await run_benchmark(
        ModelRouter(),
        targets,
        list(DEFAULT_BENCHMARK_CASES)[:2],
        suite_name="live_ollama_bench",
        timeout_seconds=180.0,
    )
    assert len(report.summaries) == len(targets)
    assert all(s.cases_available == 2 for s in report.summaries)
    assert all(s.total_tokens > 0 for s in report.summaries)
    assert all(s.total_cost_usd == 0.0 for s in report.summaries)
