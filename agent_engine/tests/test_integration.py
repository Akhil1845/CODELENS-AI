"""Focused unit tests for workflow serialization and task_id compatibility helpers."""

from __future__ import annotations

from types import SimpleNamespace

from agent_engine.integration import extract_agent_task_id, serialize_workflow_response
from shared.enums import AgentStatus, ApprovalStatus


def test_extract_agent_task_id_supports_top_level_and_metadata() -> None:
    assert extract_agent_task_id({"task_id": "t_top", "metadata": {"task_id": "t_meta"}}) == "t_top"
    assert extract_agent_task_id({"metadata": {"task_id": "t_meta"}}) == "t_meta"
    assert extract_agent_task_id({"metadata": {}}) is None
    assert extract_agent_task_id(SimpleNamespace(task_id="t_obj", metadata={})) == "t_obj"
    assert extract_agent_task_id(SimpleNamespace(metadata={"task_id": "t_obj_meta"})) == "t_obj_meta"
    assert extract_agent_task_id(None) is None


def test_serialize_workflow_response_completed_state() -> None:
    payload = serialize_workflow_response(
        {
            "task_id": "task_1",
            "project_id": "proj_1",
            "status": AgentStatus.COMPLETED.value,
            "routing_reason": "named_workflow:security_audit",
            "selected_agents": ["project_analysis", "security"],
            "execution_plan": ["project_analysis", "security"],
            "agent_outputs": {"project_analysis": {"status": "completed"}},
            "rag_indexed": False,
            "approval_required": False,
            "approval_status": ApprovalStatus.APPROVED.value,
            "approval_gate": {"requires_approval": False},
            "execution_logs": [{"event": "workflow_completed"}],
            "evaluation_summary": {"agents_executed": 1},
            "llm_usage": {"total_calls": 2, "total_tokens": 512, "total_cost_usd": 0.0},
            "errors": [],
            "summary": "Done.",
            "started_at": "2026-12-27T00:00:00+00:00",
            "completed_at": "2026-12-27T00:00:01+00:00",
            "total_execution_time": 1.0,
        }
    )
    assert payload["task_id"] == "task_1"
    assert payload["status"] == AgentStatus.COMPLETED.value
    assert payload["interrupted"] is False
    assert payload["interrupt_payload"] is None
    assert payload["approval_required"] is False
    assert payload["evaluation_summary"] == {"agents_executed": 1}
    assert payload["llm_usage"]["total_calls"] == 2
    assert payload["llm_usage"]["total_tokens"] == 512


def test_serialize_workflow_response_interrupted_state() -> None:
    interrupt_obj = SimpleNamespace(
        value={
            "task_id": "task_int",
            "approval_gate": {"requires_approval": True, "status": "pending"},
        }
    )
    payload = serialize_workflow_response(
        {
            "task_id": "task_int",
            "project_id": "proj_1",
            "status": AgentStatus.RUNNING.value,
            "__interrupt__": (interrupt_obj,),
        }
    )
    assert payload["interrupted"] is True
    assert payload["status"] == AgentStatus.BLOCKED.value
    assert payload["approval_required"] is True
    assert payload["approval_status"] == ApprovalStatus.PENDING.value
    assert payload["approval_gate"] == {"requires_approval": True, "status": "pending"}
    assert payload["interrupt_payload"]["task_id"] == "task_int"


def test_serialize_finalized_paused_result_from_execute() -> None:
    gate = {"requires_approval": True, "reason": "production"}
    envelope = serialize_workflow_response(
        {
            "status": "blocked",
            "awaiting_approval": True,
            "approval_gate": gate,
            "interrupts": [{"type": "approval_required", "approval_gate": gate}],
        }
    )
    assert envelope["interrupted"] is True
    assert envelope["approval_status"] == "pending"
    assert envelope["interrupt_payload"]["approval_gate"] == gate
