"""Structured execution logging and event models for the multi-agent engine."""

from __future__ import annotations

import json
import logging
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
    return record
