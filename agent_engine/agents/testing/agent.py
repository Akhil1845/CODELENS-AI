"""Testing specialist agent delegating to security_qa/."""

from __future__ import annotations

from pathlib import Path

from agent_engine.agents.base_specialist import missing_workspace_output
from agent_engine.tools.shared_tools import SharedAgentToolbox, get_shared_toolbox
from shared.contracts.agent_interface import AgentDescriptor, AgentInput, AgentOutput, BaseAgent
from shared.enums import AgentStatus, EvidenceStatus


class TestingAgent(BaseAgent):
    def __init__(self, toolbox: SharedAgentToolbox | None = None) -> None:
        self._descriptor = AgentDescriptor(
            agent_id="testing",
            name="Testing & QA Agent",
            description="Runs project tests in isolated Docker sandbox and generates pytest drafts.",
            owner_module="security_qa",
            required_tools=["security_qa.run_tests", "security_qa.generate_test_drafts"],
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

        run_report = self.toolbox.security_qa.run_tests(agent_input.project_id, path)
        drafts = self.toolbox.security_qa.generate_test_drafts(agent_input.project_id, path)

        status = (
            AgentStatus.BLOCKED
            if run_report.status == EvidenceStatus.BLOCKED
            else AgentStatus.COMPLETED
        )
        return AgentOutput(
            agent_id=self.descriptor.agent_id,
            status=status,
            project_id=agent_input.project_id,
            summary=(
                f"Test runner status={run_report.status.value}, executed={run_report.executed}, "
                f"passed={run_report.passed}, failed={run_report.failed}. "
                f"Draft templates generated: {len(drafts.get('drafts', []))}."
            ),
            artifacts={
                "test_run": run_report.model_dump(mode="json"),
                "test_drafts": drafts,
            },
        )
