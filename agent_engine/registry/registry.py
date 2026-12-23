"""Central Agent Registry supporting dependency resolution and schema inspection."""

from __future__ import annotations

from functools import lru_cache

from shared.contracts.agent_interface import AgentDescriptor, BaseAgent
from shared.exceptions import ResourceNotFoundError, ValidationError


class AgentRegistry:
    """Stores all specialist agents implementing BaseAgent and resolves execution order."""

    def __init__(self) -> None:
        self._agents: dict[str, BaseAgent] = {}

    def register(self, agent: BaseAgent, *, replace: bool = False) -> None:
        agent_id = agent.descriptor.agent_id
        if agent_id in self._agents and not replace:
            raise ValidationError(f"Agent '{agent_id}' is already registered.")
        self._agents[agent_id] = agent

    def get(self, agent_id: str) -> BaseAgent:
        if agent_id not in self._agents:
            raise ResourceNotFoundError(f"Agent '{agent_id}' is not registered.")
        return self._agents[agent_id]

    def has(self, agent_id: str) -> bool:
        return agent_id in self._agents

    def list_descriptors(self) -> list[AgentDescriptor]:
        return [agent.descriptor for agent in self._agents.values()]

    def resolve_execution_plan(self, requested_ids: list[str] | None = None) -> list[str]:
        """Topologically sort requested agents and their transitive dependencies."""
        targets = requested_ids or list(self._agents.keys())
        ordered: list[str] = []
        visiting: set[str] = set()
        visited: set[str] = set()

        def _visit(aid: str) -> None:
            if aid in visited:
                return
            if aid in visiting:
                raise ValidationError(f"Cyclic agent dependency detected at '{aid}'.")
            agent = self.get(aid)
            visiting.add(aid)
            for dep in agent.descriptor.depends_on:
                _visit(dep)
            visiting.remove(aid)
            visited.add(aid)
            ordered.append(aid)

        for aid in targets:
            _visit(aid)
        return ordered


@lru_cache(maxsize=1)
def get_agent_registry() -> AgentRegistry:
    return AgentRegistry()
