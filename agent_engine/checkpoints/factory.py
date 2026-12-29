"""Opt-in checkpointer factory for resumable human-in-the-loop orchestrator workflows."""

from __future__ import annotations

from typing import Any

from langgraph.checkpoint.memory import MemorySaver

from agent_engine.orchestrator.graph import CentralOrchestrator
from agent_engine.registry.registry import AgentRegistry


def create_memory_checkpointer() -> MemorySaver:
    """Create an in-memory LangGraph checkpointer for local/dev interrupt-resume flows.

    Note: In-memory state does not survive process restarts. For durable HTTP resume
    across workers, coordinate a persistent backend checkpointer with Member 2.
    """
    return MemorySaver()


def create_resumable_orchestrator(
    *,
    registry: AgentRegistry | None = None,
    checkpointer: Any | None = None,
    max_retries: int = 0,
    retry_backoff_seconds: float = 0.0,
    default_timeout_seconds: float | None = None,
) -> CentralOrchestrator:
    """Construct a CentralOrchestrator wired with a LangGraph checkpointer."""
    return CentralOrchestrator(
        registry=registry,
        checkpointer=checkpointer if checkpointer is not None else create_memory_checkpointer(),
        max_retries=max_retries,
        retry_backoff_seconds=retry_backoff_seconds,
        default_timeout_seconds=default_timeout_seconds,
    )
