"""Render and persist multi-model benchmark reports as Markdown and JSON."""

from __future__ import annotations

from pathlib import Path

from agent_engine.benchmarks.models import BenchmarkReport


def render_benchmark_markdown(report: BenchmarkReport) -> str:
    """Format a BenchmarkReport as a concise comparison Markdown table."""
    lines = [
        f"# Benchmark Report: {report.suite_name}",
        "",
        f"- Started: `{report.started_at}`",
        f"- Completed: `{report.completed_at}`",
        "",
        "| Provider | Model | Passed | Pass Rate | Avg Score | Avg Latency (ms) | Tokens | Cost (USD) |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for s in report.summaries:
        lines.append(
            f"| {s.provider} | `{s.model}` | {s.cases_passed}/{s.cases_run} | "
            f"{s.pass_rate:.0%} | {s.avg_score:.2f} | {s.avg_latency_ms:.1f} | "
            f"{s.total_tokens} | ${s.total_cost_usd:.6f} |"
        )
    failures = [r for r in report.results if not r.available or (r.score and not r.score.passed)]
    if failures:
        lines += ["", "## Failures & Unavailability", ""]
        for r in failures:
            if not r.available:
                lines.append(f"- `{r.provider}:{r.model}` / `{r.case_id}` — unavailable ({r.error_type}): {r.error}")
            elif r.score is not None:
                lines.append(f"- `{r.provider}:{r.model}` / `{r.case_id}` — score={r.score.score:.2f}: {'; '.join(r.score.reasons)}")
    return "\n".join(lines) + "\n"


def write_benchmark_report(report: BenchmarkReport, output_dir: str | Path) -> tuple[Path, Path]:
    """Write JSON and Markdown benchmark artifacts to ``output_dir``."""
    target_dir = Path(output_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    json_path = target_dir / f"{report.suite_name}.json"
    md_path = target_dir / f"{report.suite_name}.md"
    json_path.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    md_path.write_text(render_benchmark_markdown(report), encoding="utf-8")
    return json_path, md_path
