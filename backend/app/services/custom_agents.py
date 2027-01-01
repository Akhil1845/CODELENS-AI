"""Backend service bridging persisted custom agent definitions with the agent engine (REQ-47).

Definitions live in PostgreSQL (``custom_agents`` table) so they survive restarts and
are shareable across workers. The in-process ``CustomAgentStore`` and ``AgentRegistry``
are synced from the database whenever definitions change or before execution.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from agent_engine.custom_agents.schema import CustomAgentDefinition
from agent_engine.custom_agents.store import get_custom_agent_store
from agent_engine.registry.registry import get_agent_registry
from backend.app.models.entities import CustomAgentRecord
from shared.exceptions import ResourceNotFoundError


class CustomAgentService:
    """CRUD + runtime registration for declarative custom agents."""

    def __init__(self, db: Session) -> None:
        self.db = db

    @staticmethod
    def _to_definition(record: CustomAgentRecord) -> CustomAgentDefinition:
        return CustomAgentDefinition.model_validate(record.definition)

    def list_records(self) -> list[CustomAgentRecord]:
        return (
            self.db.query(CustomAgentRecord)
            .order_by(CustomAgentRecord.created_at.asc())
            .all()
        )

    def list_definitions(self) -> list[CustomAgentDefinition]:
        return [self._to_definition(r) for r in self.list_records()]

    def get_record(self, agent_id: str) -> CustomAgentRecord:
        record = (
            self.db.query(CustomAgentRecord)
            .filter(CustomAgentRecord.agent_id == agent_id)
            .first()
        )
        if record is None:
            raise ResourceNotFoundError(f"Custom agent '{agent_id}' not found.")
        return record

    def get_definition(self, agent_id: str) -> CustomAgentDefinition:
        return self._to_definition(self.get_record(agent_id))

    def save_definition(
        self,
        definition: CustomAgentDefinition,
        *,
        created_by: str | None = None,
    ) -> CustomAgentRecord:
        """Upsert a definition by ``agent_id`` and sync the runtime registry."""
        record = (
            self.db.query(CustomAgentRecord)
            .filter(CustomAgentRecord.agent_id == definition.agent_id)
            .first()
        )
        payload = definition.model_dump(mode="json")
        if record is None:
            record = CustomAgentRecord(
                agent_id=definition.agent_id,
                name=definition.name,
                description=definition.description,
                definition=payload,
                created_by=created_by,
            )
            self.db.add(record)
        else:
            record.name = definition.name
            record.description = definition.description
            record.definition = payload
        self.db.commit()
        self.db.refresh(record)
        self._sync_one(definition)
        return record

    def delete_definition(self, agent_id: str) -> None:
        record = self.get_record(agent_id)
        self.db.delete(record)
        self.db.commit()
        registry = get_agent_registry()
        if registry.has(agent_id):
            registry.unregister(agent_id)
        store = get_custom_agent_store()
        if any(d.agent_id == agent_id for d in store.list_all()):
            store.delete(agent_id)

    def _sync_one(self, definition: CustomAgentDefinition) -> None:
        store = get_custom_agent_store()
        store.save(definition)
        store.register_into(definition.agent_id, get_agent_registry(), replace=True)

    def sync_runtime(self) -> None:
        """Load every persisted definition into the in-process store and registry.

        Called before listing the registry or executing workflows so agents created
        in previous sessions (or by other workers sharing the DB) are runnable.
        """
        store = get_custom_agent_store()
        registry = get_agent_registry()
        for definition in self.list_definitions():
            store.save(definition)
            store.register_into(definition.agent_id, registry, replace=True)

    def record_payload(self, record: CustomAgentRecord) -> dict[str, Any]:
        return {
            "id": record.id,
            "agent_id": record.agent_id,
            "name": record.name,
            "description": record.description,
            "definition": record.definition,
            "created_by": record.created_by,
            "created_at": record.created_at.isoformat() if record.created_at else None,
            "updated_at": record.updated_at.isoformat() if record.updated_at else None,
        }
