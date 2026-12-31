"""Shared LangGraph workflow state schema and execution configuration models."""

from __future__ import annotations

from typing import Annotated, Any, TypedDict

from pydantic import BaseModel, Field


class RetryConfig(BaseModel):
    """Configurable retry and timeout policy for orchestrator agent execution."""

    max_retries: int = Field(default=0, ge=0, le=5)
    retry_backoff_seconds: float = Field(default=0.0, ge=0.0, le=30.0)
    default_timeout_seconds: float | None = Field(default=None, gt=0.0, le=600.0)


def append_or_reset(
    current: list[dict[str, Any]] | None, update: list[dict[str, Any]] | None
) -> list[dict[str, Any]]:
    """Reducer for fan-out branch results: append branch updates; ``None`` clears the buffer."""
    if update is None:
        return []
    return [*(current or []), *update]


class WorkflowState(TypedDict, total=False):
    """Typed shared state passed explicitly across LangGraph orchestrator nodes."""

    project_id: str
    project_path: str
    task_id: str
    instruction: str
    requested_agents: list[str]
    selected_agents: list[str]
    execution_plan: list[str]
    routing_reason: str
    parameters: dict[str, Any]
    model_provider: str | None
    model_name: str | None
    retry_config: dict[str, Any]
    agent_outputs: dict[str, dict[str, Any]]
    intelligence_report: dict[str, Any] | None
    rag_indexed: bool
    approval_required: bool
    approval_status: str
    approval_gate: dict[str, Any]
    execution_logs: list[dict[str, Any]]
    evaluation_summary: dict[str, Any]
    llm_usage: dict[str, Any]
    errors: list[str]
    summary: str
    status: str
    started_at: str
    completed_at: str
    pending_actions: list[dict[str, Any]]
    memory_context: list[dict[str, Any]]
    fix_verification: dict[str, Any]
    total_execution_time: float
    # Fan-out: each LangGraph ``Send`` branch runs one specialist and appends to ``branch_results``.
    current_agent_id: str
    branch_results: Annotated[list[dict[str, Any]], append_or_reset]
