"""Thread-safe in-memory store registering declarative custom agents into AgentRegistry."""

from __future__ import annotations

import threading
from functools import lru_cache

from agent_engine.custom_agents.executor import CustomAgent
from agent_engine.custom_agents.schema import CustomAgentDefinition
from agent_engine.registry.registry import AgentRegistry
from agent_engine.tools.shared_tools import SharedAgentToolbox
from shared.exceptions import ResourceNotFoundError


class CustomAgentStore:
    """Stores custom agent definitions and builds runnable BaseAgent instances."""

    def __init__(self) -> None:
        self._definitions: dict[str, CustomAgentDefinition] = {}
        self._lock = threading.Lock()

    def save(self, definition: CustomAgentDefinition) -> CustomAgentDefinition:
        with self._lock:
            self._definitions[definition.agent_id] = definition
        return definition

    def get(self, agent_id: str) -> CustomAgentDefinition:
        with self._lock:
            if agent_id not in self._definitions:
                raise ResourceNotFoundError(f"Custom agent '{agent_id}' not found.")
            return self._definitions[agent_id]

    def list_all(self) -> list[CustomAgentDefinition]:
        with self._lock:
            return list(self._definitions.values())

    def delete(self, agent_id: str) -> None:
        with self._lock:
            if agent_id not in self._definitions:
                raise ResourceNotFoundError(f"Custom agent '{agent_id}' not found.")
            del self._definitions[agent_id]

    def build_agent(
        self, agent_id: str, *, toolbox: SharedAgentToolbox | None = None
    ) -> CustomAgent:
        return CustomAgent(self.get(agent_id), toolbox=toolbox)

    def register_into(
        self,
        agent_id: str,
        registry: AgentRegistry,
        *,
        toolbox: SharedAgentToolbox | None = None,
        replace: bool = True,
    ) -> CustomAgent:
        definition = self.get(agent_id)
        agent = CustomAgent(definition, toolbox=toolbox)
        registry.register(agent, replace=replace, capabilities=definition.capabilities or None)
        return agent


@lru_cache(maxsize=1)
def get_custom_agent_store() -> CustomAgentStore:
    return CustomAgentStore()
