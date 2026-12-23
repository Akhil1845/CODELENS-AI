"""Shared helpers for specialist agents to consume domain modules cleanly."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from agent_engine.tools.shared_tools import SharedAgentToolbox, get_shared_toolbox
from shared.contracts.agent_interface import AgentDescriptor, AgentInput, AgentOutput, BaseAgent
from shared.enums import AgentStatus
from shared.schemas import EvidenceItem, IntelligenceReport


class IntelligenceSubsetAgent(BaseAgent):
    """Parameterizable specialist agent extracting a verified slice from IntelligenceService."""

    def __init__(
        self,
        *,
        agent_id: str,
        name: str,
        description: str,
        owner_module: str,
        depends_on: list[str] | None = None,
        toolbox: SharedAgentToolbox | None = None,
    ) -> None:
        self._descriptor = AgentDescriptor(
            agent_id=agent_id,
            name=name,
            description=description,
            owner_module=owner_module,
            required_tools=["intelligence.analyze_project"],
            supports_parallel=bool(depends_on),
            depends_on=depends_on or [],
        )
        self.toolbox = toolbox or get_shared_toolbox()

    @property
    def descriptor(self) -> AgentDescriptor:
        return self._descriptor

    def resolve_intelligence(self, agent_input: AgentInput) -> IntelligenceReport:
        cached = agent_input.context.get("intelligence_report")
        if isinstance(cached, dict):
            return IntelligenceReport.model_validate(cached)
        path = Path(agent_input.project_path or ".")
        return self.toolbox.intelligence.analyze_project(agent_input.project_id, path)


def flatten_evidence(matches: list[Any]) -> list[EvidenceItem]:
    items: list[EvidenceItem] = []
    for match in matches:
        items.extend(match.evidence)
    return items


def missing_workspace_output(agent_id: str, agent_input: AgentInput) -> AgentOutput:
    return AgentOutput(
        agent_id=agent_id,
        status=AgentStatus.BLOCKED,
        project_id=agent_input.project_id,
        errors=["Missing or non-existent project_path."],
        summary=f"Agent '{agent_id}' blocked: project workspace directory unavailable.",
    )
