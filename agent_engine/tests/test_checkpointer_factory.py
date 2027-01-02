"""Focused tests for the opt-in resumable orchestrator checkpointer factory."""

from __future__ import annotations

import pytest

from agent_engine.checkpoints.factory import (
    create_memory_checkpointer,
    create_resumable_orchestrator,
)
from agent_engine.integration import serialize_workflow_response
from agent_engine.orchestrator.graph import CentralOrchestrator
from agent_engine.registry.registry import AgentRegistry
from shared.contracts.agent_interface import AgentDescriptor, AgentInput, AgentOutput, BaseAgent
from shared.enums import AgentStatus, ApprovalStatus


class _ActionAgent(BaseAgent):
    def __init__(self, calls: list[str]) -> None:
        self._calls = calls
        self._descriptor = AgentDescriptor(
            agent_id="gated_action",
            name="Gated Action Agent",
            description="Records execution after human approval.",
            owner_module="agent_engine",
            supports_parallel=True,
        )

    @property
    def descriptor(self) -> AgentDescriptor:
        return self._descriptor

    async def run(self, agent_input: AgentInput) -> AgentOutput:
        self._calls.append(agent_input.project_id)
        return AgentOutput(
            agent_id=self.descriptor.agent_id,
            status=AgentStatus.COMPLETED,
            project_id=agent_input.project_id,
            summary="Executed gated action.",
        )


async def test_resumable_orchestrator_approve_and_reject_flows() -> None:
    calls: list[str] = []
    registry = AgentRegistry()
    registry.register(_ActionAgent(calls))
    checkpointer = create_memory_checkpointer()
    orchestrator = create_resumable_orchestrator(registry=registry, checkpointer=checkpointer)

    paused = await orchestrator.execute(
        project_id="proj_chk_1",
        project_path=None,
        instruction="Run production action",
        requested_agents=["gated_action"],
        parameters={"environment": "production"},
        thread_id="thread-approve",
    )
    envelope = serialize_workflow_response(paused)
    assert envelope["interrupted"] is True
    assert envelope["approval_required"] is True
    assert envelope["approval_status"] == ApprovalStatus.PENDING.value
    assert calls == []

    approved = await orchestrator.resume_approval(
        thread_id="thread-approve",
        approved=True,
        actor="reviewer",
    )
    assert approved["status"] == AgentStatus.COMPLETED.value
    assert approved["approval_status"] == ApprovalStatus.APPROVED.value
    assert calls == ["proj_chk_1"]

    paused_reject = await orchestrator.execute(
        project_id="proj_chk_2",
        project_path=None,
        instruction="Run production action",
        requested_agents=["gated_action"],
        parameters={"require_approval": True},
        thread_id="thread-reject",
    )
    assert serialize_workflow_response(paused_reject)["interrupted"] is True

    rejected = await orchestrator.resume_approval(
        thread_id="thread-reject",
        approved=False,
        actor="reviewer",
        reason="Not approved during freeze.",
    )
    assert rejected["status"] == AgentStatus.BLOCKED.value
    assert rejected["approval_status"] == ApprovalStatus.REJECTED.value
    assert rejected["agent_outputs"] == {}
    assert calls == ["proj_chk_1"]


async def test_resume_without_checkpointer_raises_value_error() -> None:
    orchestrator = CentralOrchestrator(registry=AgentRegistry())
    with pytest.raises(ValueError, match="checkpointer"):
        await orchestrator.resume_approval(thread_id="none", approved=True)
