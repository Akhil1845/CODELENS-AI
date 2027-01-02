"""Code Analysis specialist agent delegating to code_engine/."""

from __future__ import annotations

from pathlib import Path

from agent_engine.agents.base_specialist import (
    flatten_finding_evidence,
    missing_workspace_output,
    run_blocking,
)
from agent_engine.tools.shared_tools import SharedAgentToolbox, get_shared_toolbox
from shared.contracts.agent_interface import AgentDescriptor, AgentInput, AgentOutput, BaseAgent
from shared.enums import AgentStatus


class CodeAnalysisAgent(BaseAgent):
    def __init__(self, toolbox: SharedAgentToolbox | None = None) -> None:
        self._descriptor = AgentDescriptor(
            agent_id="code_analysis",
            name="Code Analysis Agent",
            description="Runs AST symbol, complexity, and duplicate block analysis via code_engine.",
            owner_module="code_engine",
            required_tools=["code_engine.analyze_project"],
            supports_parallel=True,
            depends_on=["project_analysis"],
        )
        self.toolbox = toolbox or get_shared_toolbox()

    @property
    def descriptor(self) -> AgentDescriptor:
        return self._descriptor

    async def run(self, agent_input: AgentInput) -> AgentOutput:
        path = Path(agent_input.project_path or "")
        if not agent_input.project_path or not path.exists():
            return missing_workspace_output(self.descriptor.agent_id, agent_input)
        report = await run_blocking(
            self.toolbox.code_engine.analyze_project, agent_input.project_id, path
        )
        if report.errors:
            status = (
                AgentStatus.PARTIALLY_COMPLETED if report.files_analyzed > 0 else AgentStatus.FAILED
            )
        else:
            status = AgentStatus.COMPLETED
        return AgentOutput(
            agent_id=self.descriptor.agent_id,
            status=status,
            project_id=agent_input.project_id,
            findings=report.findings,
            evidence=flatten_finding_evidence(report.findings),
            errors=list(report.errors),
            summary=(
                f"Analyzed {report.files_analyzed} Python file(s), {len(report.symbols)} symbol(s), "
                f"avg complexity {report.average_complexity}, max complexity {report.max_complexity}."
            ),
            artifacts={"code_analysis": report.model_dump(mode="json")},
        )
