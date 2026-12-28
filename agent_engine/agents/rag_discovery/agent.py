"""RAG Discovery & Indexing specialist agent."""

from __future__ import annotations

from pathlib import Path

from agent_engine.agents.base_specialist import (
    IntelligenceSubsetAgent,
    flatten_evidence,
    missing_workspace_output,
    run_blocking,
)
from agent_engine.tools.shared_tools import SharedAgentToolbox
from shared.contracts.agent_interface import AgentInput, AgentOutput
from shared.enums import AgentStatus


class RagDiscoveryAgent(IntelligenceSubsetAgent):
    def __init__(self, toolbox: SharedAgentToolbox | None = None) -> None:
        super().__init__(
            agent_id="rag_discovery",
            name="RAG Discovery & Indexing Agent",
            description="Discovers existing RAG pipelines and indexes the project into Knowledge Engine.",
            owner_module="knowledge_engine",
            depends_on=["project_analysis"],
            toolbox=toolbox,
        )

    async def run(self, agent_input: AgentInput) -> AgentOutput:
        path = Path(agent_input.project_path or "")
        if not agent_input.project_path or not path.exists():
            return missing_workspace_output(self.descriptor.agent_id, agent_input)

        report = await run_blocking(self.resolve_intelligence, agent_input)
        summary = await run_blocking(self.toolbox.knowledge.ingest_project, agent_input.project_id, path)

        if summary.errors:
            status = (
                AgentStatus.PARTIALLY_COMPLETED
                if summary.indexed_files > 0
                else AgentStatus.FAILED
            )
        else:
            status = AgentStatus.COMPLETED

        return AgentOutput(
            agent_id=self.descriptor.agent_id,
            status=status,
            project_id=agent_input.project_id,
            evidence=flatten_evidence(report.rag_components),
            errors=list(summary.errors),
            summary=(
                f"RAG components detected: {len(report.rag_components)}. "
                f"Indexed {summary.indexed_files} file(s) ({summary.total_chunks} chunk(s)) "
                f"into {summary.vector_store}."
            ),
            artifacts={
                "rag_components": [m.model_dump(mode="json") for m in report.rag_components],
                "indexing_summary": summary.model_dump(mode="json"),
            },
        )
