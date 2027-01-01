"""Serialization and contract-compatibility helpers for backend/API integration.

These helpers live inside ``agent_engine/`` so Member 2 (``backend/``) can consume
approval, execution-log, evaluation, and LangGraph interrupt fields cleanly without
coupling ``agent_engine`` to FastAPI/SQLAlchemy or modifying ``shared/`` prematurely.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from shared.enums import AgentStatus, ApprovalStatus


class WorkflowResponseEnvelope(BaseModel):
    """JSON-serializable summary envelope derived from a LangGraph WorkflowState result."""

    task_id: str = ""
    project_id: str = ""
    status: str = AgentStatus.PENDING.value
    routing_reason: str = ""
    selected_agents: list[str] = Field(default_factory=list)
    execution_plan: list[str] = Field(default_factory=list)
    agent_outputs: dict[str, dict[str, Any]] = Field(default_factory=dict)
    rag_indexed: bool = False
    approval_required: bool = False
    approval_status: str = ApprovalStatus.APPROVED.value
    approval_gate: dict[str, Any] = Field(default_factory=dict)
    execution_logs: list[dict[str, Any]] = Field(default_factory=list)
    evaluation_summary: dict[str, Any] = Field(default_factory=dict)
    llm_usage: dict[str, Any] = Field(default_factory=dict)
    errors: list[str] = Field(default_factory=list)
    summary: str = ""
    started_at: str | None = None
    completed_at: str | None = None
    total_execution_time: float = 0.0
    interrupted: bool = False
    interrupt_payload: Any = None


def extract_agent_task_id(output: dict[str, Any] | Any) -> str | None:
    """Extract task_id from either a top-level field (future contract) or metadata.

    Bridges the current ``AgentOutput`` gap (no top-level ``task_id`` field in
    ``shared/contracts/agent_interface.py``) without altering ``shared/``.
    """
    if isinstance(output, dict):
        top_level = output.get("task_id")
        if isinstance(top_level, str) and top_level:
            return top_level
        meta = output.get("metadata")
        if isinstance(meta, dict):
            meta_task = meta.get("task_id")
            if isinstance(meta_task, str) and meta_task:
                return meta_task
        return None

    top_attr = getattr(output, "task_id", None)
    if isinstance(top_attr, str) and top_attr:
        return top_attr
    meta_attr = getattr(output, "metadata", None)
    if isinstance(meta_attr, dict):
        meta_task = meta_attr.get("task_id")
        if isinstance(meta_task, str) and meta_task:
            return meta_task
    return None


def _normalize_interrupt(raw_interrupt: Any) -> Any:
    if raw_interrupt is None:
        return None
    if isinstance(raw_interrupt, list | tuple) and raw_interrupt:
        first = raw_interrupt[0]
        return getattr(first, "value", first)
    return getattr(raw_interrupt, "value", raw_interrupt)


def serialize_workflow_response(state: dict[str, Any]) -> dict[str, Any]:
    """Convert a ``CentralOrchestrator.execute()`` result into a stable API dict."""
    raw_interrupt = state.get("__interrupt__")
    if raw_interrupt is None and state.get("awaiting_approval"):
        # CentralOrchestrator.execute() finalizes interrupts into ``interrupts``.
        raw_interrupt = state.get("interrupts") or [state.get("approval_gate") or {}]
    interrupted = raw_interrupt is not None
    interrupt_payload = _normalize_interrupt(raw_interrupt) if interrupted else None

    status = (
        AgentStatus.BLOCKED.value
        if interrupted
        else str(state.get("status") or AgentStatus.PENDING.value)
    )
    approval_required = bool(state.get("approval_required", False)) or interrupted
    approval_status = (
        ApprovalStatus.PENDING.value
        if interrupted
        else str(state.get("approval_status") or ApprovalStatus.APPROVED.value)
    )
    approval_gate = dict(state.get("approval_gate") or {})
    if interrupted and not approval_gate and isinstance(interrupt_payload, dict):
        nested_gate = interrupt_payload.get("approval_gate")
        if isinstance(nested_gate, dict):
            approval_gate = dict(nested_gate)

    envelope = WorkflowResponseEnvelope(
        task_id=str(state.get("task_id") or ""),
        project_id=str(state.get("project_id") or ""),
        status=status,
        routing_reason=str(state.get("routing_reason") or ""),
        selected_agents=list(state.get("selected_agents") or []),
        execution_plan=list(state.get("execution_plan") or []),
        agent_outputs=dict(state.get("agent_outputs") or {}),
        rag_indexed=bool(state.get("rag_indexed", False)),
        approval_required=approval_required,
        approval_status=approval_status,
        approval_gate=approval_gate,
        execution_logs=list(state.get("execution_logs") or []),
        evaluation_summary=dict(state.get("evaluation_summary") or {}),
        llm_usage=dict(state.get("llm_usage") or {}),
        errors=list(state.get("errors") or []),
        summary=str(state.get("summary") or ""),
        started_at=state.get("started_at"),
        completed_at=state.get("completed_at"),
        total_execution_time=float(state.get("total_execution_time") or 0.0),
        interrupted=interrupted,
        interrupt_payload=interrupt_payload,
    )
    return envelope.model_dump(mode="json")
