"""Technology Detection specialist agent."""

from __future__ import annotations

from agent_engine.agents.base_specialist import (
    IntelligenceSubsetAgent,
    flatten_evidence,
    missing_workspace_output,
    run_blocking,
)
from agent_engine.tools.shared_tools import SharedAgentToolbox
from shared.contracts.agent_interface import AgentInput, AgentOutput
from shared.enums import AgentStatus


class TechnologyDetectionAgent(IntelligenceSubsetAgent):
    def __init__(self, toolbox: SharedAgentToolbox | None = None) -> None:
        super().__init__(
            agent_id="technology_detection",
            name="Technology Detection Agent",
            description="Identifies languages, frameworks, dependencies, databases, and infra.",
            owner_module="intelligence",
            depends_on=["project_analysis"],
            toolbox=toolbox,
        )

    async def run(self, agent_input: AgentInput) -> AgentOutput:
        if not self.has_cached_or_workspace(agent_input):
            return missing_workspace_output(self.descriptor.agent_id, agent_input)
        report = await run_blocking(self.resolve_intelligence, agent_input)
        matches = (
            report.languages
            + report.frameworks
            + report.databases
            + report.infrastructure
        )
        return AgentOutput(
            agent_id=self.descriptor.agent_id,
            status=AgentStatus.COMPLETED,
            project_id=agent_input.project_id,
            evidence=flatten_evidence(matches),
            summary=(
                f"Languages: {len(report.languages)}, Frameworks: {len(report.frameworks)}, "
                f"Databases: {len(report.databases)}, Dependencies: {len(report.dependencies)}."
            ),
            artifacts={
                "languages": [m.model_dump(mode="json") for m in report.languages],
                "frameworks": [m.model_dump(mode="json") for m in report.frameworks],
                "databases": [m.model_dump(mode="json") for m in report.databases],
                "infrastructure": [m.model_dump(mode="json") for m in report.infrastructure],
            },
        )
