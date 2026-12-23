"""Shared LangGraph workflow state schema."""

from __future__ import annotations

from typing import Any, TypedDict


class WorkflowState(TypedDict, total=False):
    """State passed across LangGraph orchestrator nodes."""

    project_id: str
    project_path: str
    task_id: str
    instruction: str
    requested_agents: list[str]
    execution_plan: list[str]
    parameters: dict[str, Any]
    agent_outputs: dict[str, dict[str, Any]]
    intelligence_report: dict[str, Any] | None
    rag_indexed: bool
    approval_required: bool
    errors: list[str]
    summary: str
    status: str
