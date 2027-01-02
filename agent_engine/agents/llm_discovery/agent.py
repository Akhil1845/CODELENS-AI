"""LLM Discovery specialist agent."""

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


class LlmDiscoveryAgent(IntelligenceSubsetAgent):
    def __init__(self, toolbox: SharedAgentToolbox | None = None) -> None:
        super().__init__(
            agent_id="llm_discovery",
            name="LLM Discovery Agent",
            description="Distinguishes active LLM invocations from declared SDK dependencies.",
            owner_module="intelligence",
            depends_on=["project_analysis"],
            toolbox=toolbox,
        )

    async def run(self, agent_input: AgentInput) -> AgentOutput:
        if not self.has_cached_or_workspace(agent_input):
            return missing_workspace_output(self.descriptor.agent_id, agent_input)
        report = await run_blocking(self.resolve_intelligence, agent_input)
        return AgentOutput(
            agent_id=self.descriptor.agent_id,
            status=AgentStatus.COMPLETED,
            project_id=agent_input.project_id,
            evidence=flatten_evidence(report.llms),
            summary=f"Detected {len(report.llms)} evidence-backed LLM integration(s).",
            artifacts={"llms": [m.model_dump(mode="json") for m in report.llms]},
        )
