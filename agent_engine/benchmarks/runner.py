"""Runner executing evaluation suites strictly per model (allow_fallback=False)."""

from __future__ import annotations

from collections import defaultdict

from agent_engine.benchmarks.models import (
    BenchmarkCase,
    BenchmarkReport,
    CaseRunResult,
    ModelBenchmarkSummary,
    ModelTarget,
)
from agent_engine.benchmarks.suite import DEFAULT_BENCHMARK_CASES, score_response
from agent_engine.metering.usage import TokenUsage
from agent_engine.model_router.router import ModelRouter
from agent_engine.observability import utc_iso_now


def _summarize_model(
    target: ModelTarget,
    results: list[CaseRunResult],
) -> ModelBenchmarkSummary:
    available = [r for r in results if r.available]
    passed = [r for r in available if r.score is not None and r.score.passed]
    scores = [r.score.score for r in available if r.score is not None]
    latencies = [r.latency_ms for r in available]
    total_tokens = sum(r.usage.total_tokens for r in available if r.usage.measured)
    costs = [r.cost_usd for r in available if r.cost_usd is not None]
    unpriced = sum(1 for r in available if r.cost_usd is None)
    resolved_model = target.model or (results[0].model if results else "")

    return ModelBenchmarkSummary(
        provider=target.provider.lower(),
        model=resolved_model,
        cases_run=len(results),
        cases_available=len(available),
        cases_passed=len(passed),
        pass_rate=round(len(passed) / len(results), 4) if results else 0.0,
        avg_score=round(sum(scores) / len(scores), 4) if scores else 0.0,
        avg_latency_ms=round(sum(latencies) / len(latencies), 2) if latencies else 0.0,
        total_tokens=total_tokens,
        total_cost_usd=round(sum(costs), 8),
        unpriced_calls=unpriced,
    )


async def run_benchmark(
    router: ModelRouter,
    models: list[ModelTarget],
    cases: list[BenchmarkCase] | None = None,
    *,
    suite_name: str = "codelens_default",
    timeout_seconds: float = 120.0,
    temperature: float = 0.0,
) -> BenchmarkReport:
    """Evaluate every ``(model, case)`` pair without fallback so scores are never misattributed."""
    active_cases = list(cases) if cases is not None else list(DEFAULT_BENCHMARK_CASES)
    started_at = utc_iso_now()
    all_results: list[CaseRunResult] = []
    grouped: dict[tuple[str, str | None], list[CaseRunResult]] = defaultdict(list)

    for target in models:
        prov = target.provider.lower()
        for case in active_cases:
            res = await router.generate(
                case.prompt,
                system_prompt=case.system_prompt,
                provider=prov,
                model=target.model,
                task_type=case.task_type,
                temperature=temperature,
                timeout_seconds=timeout_seconds,
                allow_fallback=False,
            )
            available = bool(res.get("available"))
            model_name = str(res.get("model") or target.model or "")
            metering = res.get("metering") or {}
            raw_usage = metering.get("usage")
            usage = TokenUsage.model_validate(raw_usage) if isinstance(raw_usage, dict) else TokenUsage()
            cost_usd = metering.get("cost_usd")
            if available:
                text = str(res.get("text") or "")
                score = score_response(case, text)
                run_res = CaseRunResult(
                    provider=prov,
                    model=model_name,
                    case_id=case.id,
                    category=case.category,
                    available=True,
                    latency_ms=float(res.get("latency_ms") or 0.0),
                    usage=usage,
                    cost_usd=float(cost_usd) if isinstance(cost_usd, int | float) else None,
                    score=score,
                    output_preview=text[:300],
                )
            else:
                run_res = CaseRunResult(
                    provider=prov,
                    model=model_name,
                    case_id=case.id,
                    category=case.category,
                    available=False,
                    error=str(res.get("error") or "provider unavailable"),
                    error_type=str(res.get("error_type") or "unreachable"),
                )
            all_results.append(run_res)
            grouped[(prov, target.model)].append(run_res)

    summaries = [
        _summarize_model(target, grouped[(target.provider.lower(), target.model)])
        for target in models
    ]
    return BenchmarkReport(
        suite_name=suite_name,
        started_at=started_at,
        completed_at=utc_iso_now(),
        models=models,
        results=all_results,
        summaries=summaries,
    )
