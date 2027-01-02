"""Project Analysis specialist agent delegating to intelligence/."""

from __future__ import annotations

from pathlib import Path

from agent_engine.agents.base_specialist import (
    IntelligenceSubsetAgent,
    flatten_finding_evidence,
    missing_workspace_output,
    run_blocking,
)
from agent_engine.tools.shared_tools import SharedAgentToolbox
from shared.contracts.agent_interface import AgentInput, AgentOutput
from shared.enums import AgentStatus


class ProjectAnalysisAgent(IntelligenceSubsetAgent):
    def __init__(self, toolbox: SharedAgentToolbox | None = None) -> None:
        super().__init__(
            agent_id="project_analysis",
            name="Project Analysis Agent",
            description="Performs static project inventory and architecture discovery.",
            owner_module="intelligence",
            toolbox=toolbox,
        )

    async def run(self, agent_input: AgentInput) -> AgentOutput:
        path = Path(agent_input.project_path or "")
        if not agent_input.project_path or not path.exists():
            return missing_workspace_output(self.descriptor.agent_id, agent_input)
        report = await run_blocking(
            self.toolbox.intelligence.analyze_project, agent_input.project_id, path
        )
        return AgentOutput(
            agent_id=self.descriptor.agent_id,
            status=AgentStatus.COMPLETED,
            project_id=agent_input.project_id,
            findings=report.findings,
            evidence=flatten_finding_evidence(report.findings),
            summary=report.architecture_summary,
            artifacts={"intelligence_report": report.model_dump(mode="json")},
            metadata={"warnings": list(report.warnings)} if report.warnings else {},
        )
