"""Debugging specialist agent parsing tracebacks or surfacing AST errors."""

from __future__ import annotations

from agent_engine.agents.base_specialist import (
    run_blocking,
    upstream_error_message,
    upstream_output,
)
from agent_engine.tools.shared_tools import SharedAgentToolbox, get_shared_toolbox
from shared.contracts.agent_interface import AgentDescriptor, AgentInput, AgentOutput, BaseAgent
from shared.enums import AgentStatus


class DebuggingAgent(BaseAgent):
    def __init__(self, toolbox: SharedAgentToolbox | None = None) -> None:
        self._descriptor = AgentDescriptor(
            agent_id="debugging",
            name="Debugging Agent",
            description="Parses supplied stack traces and surfaces syntax/runtime blockers.",
            owner_module="code_engine",
            required_tools=["code_engine.analyze_traceback"],
            depends_on=["code_analysis"],
        )
        self.toolbox = toolbox or get_shared_toolbox()

    @property
    def descriptor(self) -> AgentDescriptor:
        return self._descriptor

    async def run(self, agent_input: AgentInput) -> AgentOutput:
        traceback_text = str(agent_input.parameters.get("traceback_text") or "")
        if traceback_text.strip():
            parsed = await run_blocking(self.toolbox.code_engine.analyze_traceback, traceback_text)
            return AgentOutput(
                agent_id=self.descriptor.agent_id,
                status=AgentStatus.COMPLETED,
                project_id=agent_input.project_id,
                summary=(
                    f"Parsed traceback: {parsed.get('exception_type') or 'unknown'} "
                    f"({len(parsed.get('frames', []))} frame(s))."
                ),
                artifacts={"parsed_traceback": parsed},
            )

        upstream_err = upstream_error_message(agent_input, "code_analysis")
        code_artifact = upstream_output(agent_input, "code_analysis")
        findings = code_artifact.get("findings", [])
        syntax_errors = [
            f for f in findings if isinstance(f, dict) and f.get("category") == "syntax_error"
        ]
        status = AgentStatus.PARTIALLY_COMPLETED if upstream_err else AgentStatus.COMPLETED
        return AgentOutput(
            agent_id=self.descriptor.agent_id,
            status=status,
            project_id=agent_input.project_id,
            errors=[upstream_err] if upstream_err else [],
            summary=(
                "No runtime traceback supplied. "
                f"Inspected AST syntax errors: {len(syntax_errors)} found."
            ),
            artifacts={"syntax_errors": syntax_errors},
        )
