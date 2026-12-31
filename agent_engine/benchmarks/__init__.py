"""Multi-model evaluation benchmark suite, runner, and reporting (REQ-45)."""

from agent_engine.benchmarks.models import (
    BenchmarkCase,
    BenchmarkReport,
    CaseRunResult,
    CaseScore,
    ModelBenchmarkSummary,
    ModelTarget,
)
from agent_engine.benchmarks.report import render_benchmark_markdown, write_benchmark_report
from agent_engine.benchmarks.runner import run_benchmark
from agent_engine.benchmarks.suite import DEFAULT_BENCHMARK_CASES, score_response

__all__ = [
    "DEFAULT_BENCHMARK_CASES",
    "BenchmarkCase",
    "BenchmarkReport",
    "CaseRunResult",
    "CaseScore",
    "ModelBenchmarkSummary",
    "ModelTarget",
    "render_benchmark_markdown",
    "run_benchmark",
    "score_response",
    "write_benchmark_report",
]
