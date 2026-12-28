"""Security specialist agent delegating to security_qa/."""

from __future__ import annotations

from pathlib import Path

from agent_engine.agents.base_specialist import (
    flatten_finding_evidence,
    missing_workspace_output,
    run_blocking,
)
from agent_engine.tools.shared_tools import SharedAgentToolbox, get_shared_toolbox
from shared.contracts.agent_interface import AgentDescriptor, AgentInput, AgentOutput, BaseAgent
from shared.enums import AgentStatus, EvidenceStatus


class SecurityAgent(BaseAgent):
    def __init__(self, toolbox: SharedAgentToolbox | None = None) -> None:
        self._descriptor = AgentDescriptor(
            agent_id="security",
            name="Security Scanner Agent",
            description="Executes secret scanning, OWASP checks, Bandit, Semgrep, and Trivy.",
            owner_module="security_qa",
            required_tools=["security_qa.scan_project"],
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
            self.toolbox.security_qa.scan_project, agent_input.project_id, path
        )
        if report.status == EvidenceStatus.BLOCKED:
            status = AgentStatus.BLOCKED
            errors = ["Security scan blocked; required scanner or workspace unavailable."]
        else:
            status = AgentStatus.COMPLETED
            errors = []
        return AgentOutput(
            agent_id=self.descriptor.agent_id,
            status=status,
            project_id=agent_input.project_id,
            findings=report.findings,
            evidence=flatten_finding_evidence(report.findings),
            errors=errors,
            summary=(
                f"Executed scanners: {', '.join(report.scanners_executed) or 'none'}. "
                f"Unavailable: {', '.join(report.scanners_unavailable.keys()) or 'none'}. "
                f"Findings: {len(report.findings)}."
            ),
            artifacts={"security_scan": report.model_dump(mode="json")},
            metadata={
                "scanners_executed": list(report.scanners_executed),
                "scanners_unavailable": dict(report.scanners_unavailable),
            },
        )
