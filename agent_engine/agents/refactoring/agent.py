"""Refactoring specialist agent surfacing AST-backed modularization opportunities."""

from __future__ import annotations

from agent_engine.agents.base_specialist import upstream_error_message, upstream_output
from agent_engine.tools.shared_tools import SharedAgentToolbox, get_shared_toolbox
from shared.contracts.agent_interface import AgentDescriptor, AgentInput, AgentOutput, BaseAgent
from shared.enums import AgentStatus


class RefactoringAgent(BaseAgent):
    def __init__(self, toolbox: SharedAgentToolbox | None = None) -> None:
        self._descriptor = AgentDescriptor(
            agent_id="refactoring",
            name="Refactoring Agent",
            description="Surfaces duplicate block and long-function refactoring opportunities.",
            owner_module="code_engine",
            depends_on=["code_analysis"],
        )
        self.toolbox = toolbox or get_shared_toolbox()

    @property
    def descriptor(self) -> AgentDescriptor:
        return self._descriptor

    async def run(self, agent_input: AgentInput) -> AgentOutput:
        upstream_err = upstream_error_message(agent_input, "code_analysis")
        code_out = upstream_output(agent_input, "code_analysis")
        refactor_items = [
            f
            for f in code_out.get("findings", [])
            if isinstance(f, dict) and f.get("category") in {"refactoring", "duplicate_code"}
        ]
        status = AgentStatus.PARTIALLY_COMPLETED if upstream_err else AgentStatus.COMPLETED
        return AgentOutput(
            agent_id=self.descriptor.agent_id,
            status=status,
            project_id=agent_input.project_id,
            errors=[upstream_err] if upstream_err else [],
            summary=f"Identified {len(refactor_items)} refactoring/deduplication opportunity(ies).",
            artifacts={"refactoring_candidates": refactor_items},
        )
