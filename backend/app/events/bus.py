"""Domain event publisher combining PostgreSQL audit trail and optional Redis pub/sub."""

from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from backend.app.audit.service import AuditService
from backend.app.jobs.redis_client import publish_redis_event
from shared.events import DomainEvent

logger = logging.getLogger(__name__)


class EventBus:
    """Publishes domain events reliably to audit log and best-effort to Redis."""

    def __init__(self, audit_service: AuditService | None = None) -> None:
        self.audit = audit_service or AuditService()

    def emit(self, db: Session, event: DomainEvent) -> None:
        self.audit.record(
            db,
            action=event.event_type,
            resource_type="domain_event",
            resource_id=event.project_id,
            project_id=event.project_id,
            actor_id=event.actor_id,
            details=event.payload,
        )
        ok, err = publish_redis_event(f"codelens:events:{event.project_id}", event.model_dump_json())
        if not ok and err:
            logger.debug("Redis event publish skipped: %s", err)
