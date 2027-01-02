"""Central Agent Registry supporting capabilities, task routing, and dependency ordering."""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from shared.contracts.agent_interface import AgentDescriptor, BaseAgent
from shared.exceptions import ResourceNotFoundError, ValidationError

# Default capability tags for the built-in CodeLens AI specialist agents.
# Covers all core domains: project analysis, architecture understanding, code review,
# debugging, security, testing, RAG assistant, documentation, project generation,
# and deployment assistant.
DEFAULT_AGENT_CAPABILITIES: dict[str, tuple[str, ...]] = {
    "project_analysis": ("project_analysis", "architecture", "inventory", "discovery"),
    "technology_detection": ("architecture", "technology_detection", "discovery"),
    "llm_discovery": ("architecture", "llm_discovery", "discovery"),
    "agent_discovery": ("architecture", "agent_discovery", "discovery"),
    "rag_discovery": ("rag", "rag_assistant", "retrieval", "indexing", "discovery"),
    "code_analysis": ("code_analysis", "architecture", "ast", "quality"),
    "code_review": ("code_review", "quality", "review"),
    "debugging": ("debugging", "traceback", "errors", "diagnostics"),
    "security": ("security", "vulnerabilities", "secrets", "owasp"),
    "testing": ("testing", "qa", "pytest"),
    "documentation": ("documentation", "docs", "summary"),
    "code_generation": ("code_generation", "generation", "patch", "implementation"),
    "project_generation": ("project_generation", "scaffold", "generation", "blueprint"),
    "refactoring": ("refactoring", "code_quality", "deduplication"),
    "devops": ("deployment", "devops", "docker", "ci_cd", "github"),
}

# Deterministic keyword-to-capability routing table used when auto_route=True.
_CAPABILITY_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("project_analysis", ("project", "analyze", "analyse", "overview", "inventory", "structure")),
    ("architecture", ("architecture", "design", "stack", "framework", "technology", "module")),
    ("code_review", ("review", "code quality", "maintainability", "pr review")),
    ("debugging", ("debug", "traceback", "stack trace", "exception", "crash", "bug", "error")),
    ("security", ("security", "vuln", "vulnerability", "secret", "owasp", "cve", "bandit")),
    ("testing", ("test", "pytest", "qa", "coverage", "unit test")),
    ("rag", ("rag", "vector", "chroma", "embedding", "retrieve", "index", "knowledge")),
    ("documentation", ("document", "documentation", "readme", "docs", "summarize")),
    (
        "code_generation",
        ("implement", "write code", "write a function", "add a function", "create a class", "patch"),
    ),
    ("project_generation", ("generate", "scaffold", "bootstrap", "new project", "blueprint")),
    ("refactoring", ("refactor", "duplicate", "clean up", "deduplicate", "complexity")),
    ("deployment", ("deploy", "deployment", "docker", "ci/cd", "ci_cd", "pipeline", "devops")),
)


class AgentRegistry:
    """Stores specialist agents implementing BaseAgent and resolves execution plans."""

    def __init__(self) -> None:
        self._agents: dict[str, BaseAgent] = {}
        self._capabilities: dict[str, tuple[str, ...]] = {}

    def register(
        self,
        agent: BaseAgent,
        *,
        replace: bool = False,
        capabilities: list[str] | set[str] | tuple[str, ...] | None = None,
    ) -> None:
        agent_id = agent.descriptor.agent_id
        if not agent_id or not agent_id.strip():
            raise ValidationError("Agent descriptor must define a non-empty agent_id.")
        if agent_id in self._agents and not replace:
            raise ValidationError(f"Agent '{agent_id}' is already registered.")
        self._agents[agent_id] = agent
        if capabilities is not None:
            normalized = tuple(
                dict.fromkeys(cap.strip().lower() for cap in capabilities if cap.strip())
            )
            self._capabilities[agent_id] = normalized
        else:
            self._capabilities[agent_id] = DEFAULT_AGENT_CAPABILITIES.get(agent_id, (agent_id,))

    def unregister(self, agent_id: str) -> None:
        if agent_id not in self._agents:
            raise ResourceNotFoundError(f"Agent '{agent_id}' is not registered.")
        del self._agents[agent_id]
        self._capabilities.pop(agent_id, None)

    def get(self, agent_id: str) -> BaseAgent:
        if agent_id not in self._agents:
            raise ResourceNotFoundError(f"Agent '{agent_id}' is not registered.")
        return self._agents[agent_id]

    def has(self, agent_id: str) -> bool:
        return agent_id in self._agents

    def get_capabilities(self, agent_id: str) -> tuple[str, ...]:
        if agent_id not in self._agents:
            raise ResourceNotFoundError(f"Agent '{agent_id}' is not registered.")
        return self._capabilities.get(agent_id, ())

    def find_by_capability(self, capability: str) -> list[BaseAgent]:
        target = capability.strip().lower()
        return [
            agent
            for agent_id, agent in self._agents.items()
            if target in self._capabilities.get(agent_id, ())
        ]

    def find_by_owner(self, owner_module: str) -> list[BaseAgent]:
        target = owner_module.strip()
        return [
            agent for agent in self._agents.values() if agent.descriptor.owner_module == target
        ]

    def select_agents_for_task(
        self,
        instruction: str,
        *,
        fallback_agents: list[str] | None = None,
    ) -> list[str]:
        """Select registered agents matching keywords/capabilities in the task instruction."""
        text = (instruction or "").strip().lower()
        matched_caps: list[str] = []
        for cap, keywords in _CAPABILITY_KEYWORDS:
            if any(kw in text for kw in keywords):
                matched_caps.append(cap)

        selected: list[str] = []
        seen: set[str] = set()
        for cap in matched_caps:
            for agent in self.find_by_capability(cap):
                aid = agent.descriptor.agent_id
                if aid not in seen:
                    seen.add(aid)
                    selected.append(aid)

        if selected:
            return selected
        candidates = fallback_agents if fallback_agents is not None else list(self._agents.keys())
        return [aid for aid in candidates if aid in self._agents]

    def list_descriptors(self) -> list[AgentDescriptor]:
        return [agent.descriptor for agent in self._agents.values()]

    def describe_registry(self) -> list[dict[str, Any]]:
        """Return full descriptor metadata enriched with registered capabilities."""
        items: list[dict[str, Any]] = []
        for agent_id, agent in self._agents.items():
            payload = agent.descriptor.model_dump(mode="json")
            payload["capabilities"] = list(self._capabilities.get(agent_id, ()))
            items.append(payload)
        return items

    def resolve_execution_plan(self, requested_ids: list[str] | None = None) -> list[str]:
        """Topologically sort requested agents and their transitive dependencies."""
        targets = requested_ids if requested_ids is not None else list(self._agents.keys())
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
