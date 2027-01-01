"""CLI entrypoint for multi-model evaluation benchmarks (REQ-45).

Usage:
    python -m agent_engine.benchmarks \
        --models ollama:qwen2.5:3b,openai:gpt-4o-mini \
        --output-dir reports/benchmarks \
        --suite-name release_check

Model specs are ``provider`` or ``provider:model`` comma-separated. Cloud
providers require their usual API-key environment variables; unavailable
providers are reported as unavailable rather than aborting the run.
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from agent_engine.benchmarks.models import ModelTarget
from agent_engine.benchmarks.report import render_benchmark_markdown, write_benchmark_report
from agent_engine.benchmarks.runner import run_benchmark
from agent_engine.benchmarks.suite import DEFAULT_BENCHMARK_CASES
from agent_engine.model_router.router import ModelRouter


def _parse_models(raw: str) -> list[ModelTarget]:
    targets: list[ModelTarget] = []
    for item in raw.split(","):
        item = item.strip()
        if not item:
            continue
        provider, _, model = item.partition(":")
        targets.append(ModelTarget(provider=provider.strip(), model=model.strip() or None))
    if not targets:
        raise SystemExit("--models must contain at least one provider[:model] entry")
    return targets


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m agent_engine.benchmarks")
    parser.add_argument("--models", required=True, help="Comma-separated provider[:model] list")
    parser.add_argument("--output-dir", default="reports/benchmarks", help="Report output directory")
    parser.add_argument("--suite-name", default="codelens_default")
    parser.add_argument("--timeout", type=float, default=120.0, help="Per-call timeout seconds")
    parser.add_argument("--max-cases", type=int, default=None, help="Limit number of suite cases")
    args = parser.parse_args(argv)

    targets = _parse_models(args.models)
    cases = list(DEFAULT_BENCHMARK_CASES)
    if args.max_cases is not None:
        cases = cases[: args.max_cases]

    report = asyncio.run(
        run_benchmark(
            ModelRouter(),
            targets,
            cases,
            suite_name=args.suite_name,
            timeout_seconds=args.timeout,
        )
    )

    json_path, md_path = write_benchmark_report(report, args.output_dir)
    sys.stdout.write(render_benchmark_markdown(report))
    sys.stdout.write(f"\nWrote {json_path} and {md_path}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
