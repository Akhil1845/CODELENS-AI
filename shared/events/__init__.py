"""Shared domain event schemas emitted across backend and engineering modules."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from shared.schemas import utc_now


class DomainEvent(BaseModel):
    """Base event envelope for audit logging, Redis pub/sub, and background triggers."""

    event_type: str
    project_id: str
    actor_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    occurred_at: datetime = Field(default_factory=utc_now)


class ProjectImportedEvent(DomainEvent):
    event_type: str = "project.imported"


class KnowledgeIndexedEvent(DomainEvent):
    event_type: str = "knowledge.indexed"


class AgentExecutionEvent(DomainEvent):
    event_type: str = "agent.executed"


class SecurityFindingDetectedEvent(DomainEvent):
    event_type: str = "security.finding_detected"


class ApprovalRequestedEvent(DomainEvent):
    event_type: str = "approval.requested"
