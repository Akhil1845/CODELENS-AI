"""Tests for the in-memory custom agent store and registry integration (REQ-47)."""

from __future__ import annotations

import pytest

from agent_engine.custom_agents.schema import CustomAgentDefinition, CustomAgentStep
from agent_engine.custom_agents.store import CustomAgentStore
from agent_engine.registry.bootstrap import register_default_agents
from agent_engine.registry.registry import AgentRegistry
from shared.exceptions import ResourceNotFoundError


def _definition(agent_id: str = "store_agent") -> CustomAgentDefinition:
    return CustomAgentDefinition(
        agent_id=agent_id,
        name="Store Agent",
        steps=[CustomAgentStep(id="s1", type="llm", prompt="hi")],
        capabilities=["custom_check"],
    )


def test_save_get_list_delete() -> None:
    store = CustomAgentStore()
    store.save(_definition("a1"))
    store.save(_definition("a2"))
    assert store.get("a1").agent_id == "a1"
    assert {d.agent_id for d in store.list_all()} == {"a1", "a2"}
    store.delete("a1")
    assert {d.agent_id for d in store.list_all()} == {"a2"}
    with pytest.raises(ResourceNotFoundError):
        store.get("a1")
    with pytest.raises(ResourceNotFoundError):
        store.delete("a1")


def test_save_overwrites_same_agent_id() -> None:
    store = CustomAgentStore()
    store.save(_definition("a1"))
    updated = _definition("a1").model_copy(update={"name": "Renamed"})
    store.save(updated)
    assert store.get("a1").name == "Renamed"
    assert len(store.list_all()) == 1


def test_register_into_registry_exposes_agent() -> None:
    store = CustomAgentStore()
    store.save(_definition("reg_agent"))
    registry = AgentRegistry()
    agent = store.register_into("reg_agent", registry)
    assert registry.has("reg_agent")
    assert registry.get("reg_agent") is agent
    assert "custom_check" in registry.get_capabilities("reg_agent")
    plan = registry.resolve_execution_plan(["reg_agent"])
    assert plan == ["reg_agent"]


def test_register_into_runs_after_builtin_via_plan_order() -> None:
    store = CustomAgentStore()
    definition = _definition("late_agent").model_copy(
        update={"depends_on": ["project_analysis"], "run_after": ["code_analysis"]}
    )
    store.save(definition)
    registry = register_default_agents(AgentRegistry())
    store.register_into("late_agent", registry)
    # depends_on pulls project_analysis into the plan automatically.
    plan = registry.resolve_execution_plan(["late_agent"])
    assert plan.index("project_analysis") < plan.index("late_agent")


def test_build_agent_returns_custom_agent_instance() -> None:
    from agent_engine.custom_agents.executor import CustomAgent

    store = CustomAgentStore()
    store.save(_definition("b1"))
    agent = store.build_agent("b1")
    assert isinstance(agent, CustomAgent)
    assert agent.descriptor.agent_id == "b1"
    assert agent.descriptor.run_after == []
