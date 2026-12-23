"""Code Review specialist agent combining AST review findings with RAG context."""

from __future__ import annotations

from agent_engine.tools.shared_tools import SharedAgentToolbox, get_shared_toolbox
from shared.contracts.agent_interface import AgentDescriptor, AgentInput, AgentOutput, BaseAgent
from shared.enums import AgentStatus


class CodeReviewAgent(BaseAgent):
    def __init__(self, toolbox: SharedAgentToolbox | None = None) -> None:
        self._descriptor = AgentDescriptor(
            agent_id="code_review",
            name="Code Review Agent",
            description="Summarizes AST review findings and retrieves supporting RAG citations.",
            owner_module="code_engine",
            required_tools=["code_engine.analyze_project", "knowledge.retrieve_context"],
            depends_on=["code_analysis", "rag_discovery"],
        )
        self.toolbox = toolbox or get_shared_toolbox()

    @property
    def descriptor(self) -> AgentDescriptor:
        return self._descriptor

    async def run(self, agent_input: AgentInput) -> AgentOutput:
        code_out = agent_input.context.get("agent_outputs", {}).get("code_analysis", {})
        review_findings = [
            f for f in code_out.get("findings", []) if f.get("category") in {"code_review", "code_quality"}
        ]
        retrieval = self.toolbox.knowledge.retrieve_context(
            agent_input.project_id,
            agent_input.instruction or "main application entry point and error handling",
            top_k=3,
        )
        return AgentOutput(
            agent_id=self.descriptor.agent_id,
            status=AgentStatus.COMPLETED,
            project_id=agent_input.project_id,
            summary=(
                f"Reviewed code with {len(review_findings)} AST quality/complexity finding(s) and "
                f"{len(retrieval.citations)} grounded RAG citation(s)."
            ),
            artifacts={
                "review_findings": review_findings,
                "citations": [c.model_dump(mode="json") for c in retrieval.citations],
            },
        )
