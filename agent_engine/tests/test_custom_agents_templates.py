"""Tests for safe template rendering used by custom agent steps (REQ-47)."""

from __future__ import annotations

from agent_engine.custom_agents.templates import render_template


def test_simple_placeholder_substitution() -> None:
    ctx = {"instruction": "fix the bug", "project_id": "p1"}
    assert render_template("Task: {{instruction}}", ctx) == "Task: fix the bug"


def test_nested_step_output_lookup() -> None:
    ctx = {"steps": {"s1": "hello world"}}
    assert render_template("Got: {{steps.s1}}", ctx) == "Got: hello world"


def test_missing_key_renders_empty_string() -> None:
    assert render_template("[{{missing}}]", {}) == "[]"


def test_recursion_into_lists_and_dicts() -> None:
    value = {"a": ["{{x}}", {"b": "{{y}}"}]}
    assert render_template(value, {"x": "1", "y": "2"}) == {"a": ["1", {"b": "2"}]}


def test_non_string_scalars_pass_through() -> None:
    assert render_template(42, {}) == 42
    assert render_template(None, {}) is None
    assert render_template(True, {}) is True


def test_no_eval_or_code_execution() -> None:
    # Template syntax must never evaluate expressions.
    ctx = {"x": "1"}
    assert render_template("{{x.__class__}}", ctx) == ""
    # Placeholders outside the safe key grammar are left literal — never evaluated.
    assert render_template("{{__import__('os')}}", ctx) == "{{__import__('os')}}"
