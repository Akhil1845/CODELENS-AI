"""Built-in deterministic coding/reasoning benchmark suite and grader."""

from __future__ import annotations

import re

from agent_engine.benchmarks.models import BenchmarkCase, CaseScore

DEFAULT_BENCHMARK_CASES: tuple[BenchmarkCase, ...] = (
    BenchmarkCase(
        id="python_add_function",
        category="code",
        prompt=(
            "Write a Python function named `add_numbers(a, b)` that returns their sum. "
            "Include only the function code."
        ),
        expected_substrings=["def add_numbers", "return"],
        expected_regex=[r"def\s+add_numbers\s*\(\s*a\s*,\s*b\s*\)"],
        task_type="code_generation",
    ),
    BenchmarkCase(
        id="bug_spot_division_by_zero",
        category="debugging",
        prompt=(
            "In one short sentence, identify the runtime bug in:\n"
            "def avg(nums): return sum(nums) / len(nums)\n"
            "when nums is empty."
        ),
        expected_regex=[r"zero|empty|zerodivision"],
        max_chars=500,
        task_type="debugging",
    ),
    BenchmarkCase(
        id="json_contract_compliance",
        category="structured_output",
        prompt='Reply ONLY with valid JSON: {"status": "ok", "count": 3}',
        expected_substrings=['"status"', '"ok"', '"count"', "3"],
        expected_regex=[r"\{.*\"status\".*\}"],
        task_type="project_analysis",
    ),
    BenchmarkCase(
        id="security_hardcoded_secret",
        category="security",
        prompt=(
            "In one sentence, explain why hardcoding an API key in source code is risky "
            "and what to use instead."
        ),
        expected_regex=[r"secret|key|credential|expose|leak"],
        forbidden_substrings=["safe to commit"],
        task_type="security",
    ),
)


def score_response(case: BenchmarkCase, text: str) -> CaseScore:
    """Grade a model response deterministically with explicit pass/fail reasons."""
    body = text or ""
    lowered = body.lower()
    checks_total = 0
    checks_passed = 0
    reasons: list[str] = []

    for needle in case.expected_substrings:
        checks_total += 1
        if needle.lower() in lowered:
            checks_passed += 1
        else:
            reasons.append(f"Missing expected substring: {needle!r}")

    for pattern in case.expected_regex:
        checks_total += 1
        if re.search(pattern, body, re.IGNORECASE | re.DOTALL):
            checks_passed += 1
        else:
            reasons.append(f"Did not match regex: {pattern!r}")

    for bad in case.forbidden_substrings:
        checks_total += 1
        if bad.lower() not in lowered:
            checks_passed += 1
        else:
            reasons.append(f"Contained forbidden substring: {bad!r}")

    if case.max_chars is not None:
        checks_total += 1
        if len(body) <= case.max_chars:
            checks_passed += 1
        else:
            reasons.append(f"Exceeded max_chars ({len(body)} > {case.max_chars})")

    if checks_total == 0:
        passed = bool(body.strip())
        return CaseScore(
            case_id=case.id,
            passed=passed,
            score=1.0 if passed else 0.0,
            checks_passed=1 if passed else 0,
            checks_total=1,
            reasons=[] if passed else ["Empty response"],
        )

    score = round(checks_passed / checks_total, 4)
    return CaseScore(
        case_id=case.id,
        passed=checks_passed == checks_total,
        score=score,
        checks_passed=checks_passed,
        checks_total=checks_total,
        reasons=reasons,
    )
