"""Validation tests for declarative custom agent schemas (REQ-47)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from agent_engine.custom_agents.schema import (
    ALLOWED_CUSTOM_TOOLS,
    CustomAgentDefinition,
    CustomAgentStep,
)


def _llm_step(step_id: str = "s1", **overrides: object) -> CustomAgentStep:
    return CustomAgentStep(id=step_id, type="llm", prompt="Say hi", **overrides)  # type: ignore[arg-type]


def test_llm_step_requires_prompt() -> None:
    with pytest.raises(ValidationError, match="requires a non-empty prompt"):
        CustomAgentStep(id="s1", type="llm", prompt="   ")


def test_tool_step_rejects_unknown_tool() -> None:
    with pytest.raises(ValidationError, match="unsupported tool"):
        CustomAgentStep(id="s1", type="tool", tool_name="rm_rf_everything")


def test_tool_step_accepts_allowlisted_tools() -> None:
    for tool in sorted(ALLOWED_CUSTOM_TOOLS):
        step = CustomAgentStep(id="s1", type="tool", tool_name=tool)
        assert step.tool_name == tool


def test_mcp_step_requires_server_and_tool() -> None:
    with pytest.raises(ValidationError, match="requires both"):
        CustomAgentStep(id="s1", type="mcp", server="srv")
    with pytest.raises(ValidationError, match="requires both"):
        CustomAgentStep(id="s1", type="mcp", tool_name="echo")


def test_condition_step_requires_source_step() -> None:
    with pytest.raises(ValidationError, match="requires 'source_step'"):
        CustomAgentStep(id="s1", type="condition")


def test_step_id_pattern_enforced() -> None:
    with pytest.raises(ValidationError):
        CustomAgentStep(id="bad id!", type="llm", prompt="x")


def test_definition_rejects_duplicate_step_ids() -> None:
    with pytest.raises(ValidationError, match="must be unique"):
        CustomAgentDefinition(
            agent_id="dup",
            name="Dup",
            steps=[_llm_step("a"), _llm_step("a")],
        )


def test_definition_rejects_unknown_next_step() -> None:
    with pytest.raises(ValidationError, match="unknown step"):
        CustomAgentDefinition(
            agent_id="badref",
            name="BadRef",
            steps=[_llm_step("a", next_step="missing")],
        )


def test_definition_rejects_self_reference() -> None:
    with pytest.raises(ValidationError, match="cannot reference itself"):
        CustomAgentDefinition(
            agent_id="selfref",
            name="SelfRef",
            steps=[_llm_step("a", next_step="a")],
        )


def test_definition_rejects_unknown_condition_source() -> None:
    with pytest.raises(ValidationError, match="unknown source_step"):
        CustomAgentDefinition(
            agent_id="badcond",
            name="BadCond",
            steps=[
                CustomAgentStep(
                    id="c1",
                    type="condition",
                    source_step="nope",
                    on_true="a",
                    on_false="a",
                ),
                _llm_step("a"),
            ],
        )


def test_definition_requires_at_least_one_step() -> None:
    with pytest.raises(ValidationError):
        CustomAgentDefinition(agent_id="empty", name="Empty", steps=[])


def test_valid_definition_roundtrips() -> None:
    definition = CustomAgentDefinition(
        agent_id="review_helper",
        name="Review Helper",
        description="Two-step helper",
        steps=[
            CustomAgentStep(id="read", type="tool", tool_name="list_files"),
            CustomAgentStep(
                id="check",
                type="condition",
                source_step="read",
                operator="not_empty",
                on_true="done",
                on_false="done",
            ),
            CustomAgentStep(id="done", type="llm", prompt="Summarize {{steps.read}}"),
        ],
        capabilities=["custom_check"],
        depends_on=["project_analysis"],
        requires_approval=True,
    )
    assert definition.agent_id == "review_helper"
    assert definition.steps[1].type == "condition"
    dumped = definition.model_dump(mode="json")
    assert CustomAgentDefinition.model_validate(dumped) == definition
