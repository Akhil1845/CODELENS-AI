"""Unit tests for deterministic benchmark grading."""

from __future__ import annotations

from agent_engine.benchmarks.models import BenchmarkCase
from agent_engine.benchmarks.suite import DEFAULT_BENCHMARK_CASES, score_response


def test_default_suite_has_unique_ids() -> None:
    ids = [c.id for c in DEFAULT_BENCHMARK_CASES]
    assert len(ids) == len(set(ids))
    assert len(ids) >= 4


def test_score_response_checks_substrings_regex_forbidden_and_length() -> None:
    case = BenchmarkCase(
        id="c1",
        prompt="p",
        expected_substrings=["def foo"],
        expected_regex=[r"return\s+1"],
        forbidden_substrings=["eval("],
        max_chars=40,
    )
    good = score_response(case, "def foo():\n    return 1")
    assert good.passed is True and good.score == 1.0 and good.reasons == []

    bad = score_response(case, "eval('1') " + ("x" * 50))
    assert bad.passed is False
    assert bad.checks_total == 4
    assert bad.checks_passed == 0
    assert len(bad.reasons) == 4


def test_score_response_without_rules_checks_non_empty() -> None:
    case = BenchmarkCase(id="empty_rule", prompt="p")
    assert score_response(case, "answer").passed is True
    assert score_response(case, "   ").passed is False
