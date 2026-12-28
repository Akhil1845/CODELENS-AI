"""Testing specialist agent delegating to security_qa/."""

from __future__ import annotations

from pathlib import Path

from agent_engine.agents.base_specialist import missing_workspace_output, run_blocking
from agent_engine.tools.shared_tools import SharedAgentToolbox, get_shared_toolbox
from agent_engine.tools.test_report import parse_pytest_report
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

        raw_target = agent_input.parameters.get("target_file")
        target_file = str(raw_target) if raw_target else None

        run_report = await run_blocking(
            self.toolbox.security_qa.run_tests, agent_input.project_id, path
        )
        drafts = await run_blocking(
            self.toolbox.security_qa.generate_test_drafts,
            agent_input.project_id,
            path,
            target_file=target_file,
        )
        supplied_report = agent_input.parameters.get("test_report")
        report_analysis = (
            parse_pytest_report(supplied_report)
            if isinstance(supplied_report, str) and supplied_report.strip()
            else None
        )
        draft_list = drafts.get("drafts")
        draft_count = len(draft_list) if isinstance(draft_list, list) else 0

        if run_report.status == EvidenceStatus.BLOCKED:
            status = AgentStatus.BLOCKED
            reason = run_report.output.strip() or "Sandboxed test runner is blocked or unavailable."
            errors = [reason[:300]]
        else:
            status = AgentStatus.COMPLETED
            errors = []
        if report_analysis is not None and not report_analysis["recognized"]:
            errors.append("Supplied test_report has no recognizable pytest summary line.")

        return AgentOutput(
            agent_id=self.descriptor.agent_id,
            status=status,
            project_id=agent_input.project_id,
            errors=errors,
            summary=(
                f"Test runner status={run_report.status.value}, executed={run_report.executed}, "
                f"passed={run_report.passed}, failed={run_report.failed}. "
                f"Draft templates generated: {draft_count}."
                + (
                    f" Supplied report: passed={report_analysis['passed']}, "
                    f"failed={report_analysis['failed']}, errors={report_analysis['errors']}."
                    if report_analysis and report_analysis["recognized"]
                    else ""
                )
            ),
            artifacts={
                "test_run": run_report.model_dump(mode="json"),
                "test_drafts": drafts,
                **({"supplied_report_analysis": report_analysis} if report_analysis else {}),
            },
        )
