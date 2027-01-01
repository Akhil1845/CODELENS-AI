"""Orchestrator integration tests for registered custom agents (REQ-47)."""

from __future__ import annotations

from pathlib import Path

from agent_engine.custom_agents.schema import CustomAgentDefinition, CustomAgentStep
from agent_engine.custom_agents.store import CustomAgentStore
from agent_engine.orchestrator.graph import CentralOrchestrator
from agent_engine.registry.bootstrap import register_default_agents
from agent_engine.registry.registry import AgentRegistry
from shared.enums import AgentStatus


def _tool_only_definition(agent_id: str = "custom_orch") -> CustomAgentDefinition:
    return CustomAgentDefinition(
        agent_id=agent_id,
        name="Orchestrated Custom Agent",
        steps=[
            CustomAgentStep(id="ls", type="tool", tool_name="list_files"),
            CustomAgentStep(
                id="check",
                type="condition",
                source_step="ls",
                operator="not_empty",
                on_true="report",
                on_false="report",
            ),
            CustomAgentStep(id="report", type="tool", tool_name="parse_file_blocks", arguments={"text": ""}),
        ],
        capabilities=["custom_check"],
    )


async def test_custom_agent_runs_through_central_orchestrator(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text("x = 1\n", encoding="utf-8")
    registry = register_default_agents(AgentRegistry())
    store = CustomAgentStore()
    store.save(_tool_only_definition())
    store.register_into("custom_orch", registry)

    orchestrator = CentralOrchestrator(registry=registry, max_retries=0)
    result = await orchestrator.execute(
        project_id="proj_custom",
        project_path=str(tmp_path),
        instruction="Run the custom checklist agent",
        requested_agents=["custom_orch"],
    )
    assert result["status"] == AgentStatus.COMPLETED.value
    output = result["agent_outputs"]["custom_orch"]
    assert output["status"] == AgentStatus.COMPLETED.value
    assert output["metadata"]["custom_agent"] is True
    assert "app.py" in output["artifacts"]["step_outputs"]["ls"]
    # Per-task metering summary is attached even when no LLM was called.
    assert "llm_usage" in result
    assert result["llm_usage"]["total_calls"] == 0
    assert result["llm_usage"]["records"] == []


async def test_custom_agent_dependency_orders_after_project_analysis(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text("a = 1\n", encoding="utf-8")
    definition = CustomAgentDefinition(
        agent_id="custom_dep",
        name="Dependent Custom",
        steps=[CustomAgentStep(id="s", type="tool", tool_name="list_files")],
        depends_on=["project_analysis"],
    )
    registry = register_default_agents(AgentRegistry())
    store = CustomAgentStore()
    store.save(definition)
    store.register_into("custom_dep", registry)

    orchestrator = CentralOrchestrator(registry=registry, max_retries=0)
    result = await orchestrator.execute(
        project_id="proj_dep",
        project_path=str(tmp_path),
        instruction="Analyze then run custom agent",
        requested_agents=["custom_dep"],
    )
    assert result["status"] == AgentStatus.COMPLETED.value
    plan = result["execution_plan"]
    assert plan.index("project_analysis") < plan.index("custom_dep")
    assert "custom_dep" in result["agent_outputs"]


async def test_custom_agent_requires_approval_pauses_and_resumes(tmp_path: Path) -> None:
    from langgraph.checkpoint.memory import MemorySaver

    definition = CustomAgentDefinition(
        agent_id="custom_gated",
        name="Gated Custom",
        steps=[CustomAgentStep(id="s", type="tool", tool_name="list_files")],
        requires_approval=True,
    )
    registry = register_default_agents(AgentRegistry())
    store = CustomAgentStore()
    store.save(definition)
    store.register_into("custom_gated", registry)

    orchestrator = CentralOrchestrator(registry=registry, checkpointer=MemorySaver())
    paused = await orchestrator.execute(
        project_id="proj_gate",
        project_path=str(tmp_path),
        instruction="Run gated custom agent",
        requested_agents=["custom_gated"],
    )
    assert paused["awaiting_approval"] is True
    assert paused["status"] == AgentStatus.BLOCKED.value
    assert "custom_gated" not in paused["agent_outputs"]
    gate = paused["approval_gate"]
    assert any("custom_gated" in t for t in gate.get("triggered_by", []))

    resumed = await orchestrator.resume_approval(
        thread_id=paused["thread_id"], approved=True, actor="reviewer"
    )
    assert not resumed.get("awaiting_approval")
    assert resumed["agent_outputs"]["custom_gated"]["status"] == AgentStatus.COMPLETED.value
