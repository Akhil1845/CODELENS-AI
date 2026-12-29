"""Structured execution logging and event models for the multi-agent engine."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from contextvars import ContextVar, Token
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field

logger = logging.getLogger("codelens.agent_engine")


def utc_iso_now() -> str:
    """Return timezone-aware UTC ISO-8601 timestamp string."""
    return datetime.now(UTC).isoformat()


class ExecutionEvent(BaseModel):
    """Structured observability event recorded during workflow and agent execution."""

    timestamp: str = Field(default_factory=utc_iso_now)
    task_id: str
    project_id: str
    node: str
    event: str
    status: str | None = None
    agent_id: str | None = None
    attempt: int | None = None
    duration_seconds: float | None = None
    details: dict[str, Any] = Field(default_factory=dict)


EventListener = Callable[[dict[str, Any]], None]
_event_listener: ContextVar[EventListener | None] = ContextVar("event_listener", default=None)


def set_event_listener(listener: EventListener | None) -> Token[EventListener | None]:
    """Stream every recorded event to ``listener`` within the current context (e.g. SSE)."""
    return _event_listener.set(listener)


def reset_event_listener(token: Token[EventListener | None]) -> None:
    _event_listener.reset(token)


_FINISHED_AGENT_EVENTS = frozenset(
    {"agent_completed", "agent_failed", "agent_timed_out", "agent_blocked"}
)


def progress_from_events(events: list[dict[str, Any]], plan: list[str]) -> dict[str, Any]:
    """Derive progress from recorded events only (no estimates)."""
    finished = {
        e.get("agent_id")
        for e in events
        if e.get("agent_id") in plan and e.get("event") in _FINISHED_AGENT_EVENTS
    }
    total = len(plan)
    return {
        "total_agents": total,
        "finished_agents": len(finished),
        "percent": round(100.0 * len(finished) / total, 1) if total else 100.0,
        "last_event": events[-1].get("event") if events else None,
    }


def record_event(
    events: list[dict[str, Any]],
    *,
    task_id: str,
    project_id: str,
    node: str,
    event: str,
    status: str | None = None,
    agent_id: str | None = None,
    attempt: int | None = None,
    duration_seconds: float | None = None,
    details: dict[str, Any] | None = None,
    level: int = logging.INFO,
) -> dict[str, Any]:
    """Append a structured ExecutionEvent dict to the workflow log list and emit via logging."""
    record = ExecutionEvent(
        task_id=task_id,
        project_id=project_id,
        node=node,
        event=event,
        status=status,
        agent_id=agent_id,
        attempt=attempt,
        duration_seconds=duration_seconds,
        details=details or {},
    ).model_dump(mode="json")
    events.append(record)
    logger.log(level, "%s", json.dumps(record, default=str))
    listener = _event_listener.get()
    if listener is not None:
        try:
            listener(record)
        except Exception:
            logger.exception("Execution event listener failed; continuing workflow.")
    return record
