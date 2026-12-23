"""Documentation specialist agent synthesizing grounded project documentation via RAG."""

from __future__ import annotations

from agent_engine.tools.shared_tools import SharedAgentToolbox, get_shared_toolbox
from shared.contracts.agent_interface import AgentDescriptor, AgentInput, AgentOutput, BaseAgent
from shared.enums import AgentStatus


class DocumentationAgent(BaseAgent):
    def __init__(self, toolbox: SharedAgentToolbox | None = None) -> None:
        self._descriptor = AgentDescriptor(
            agent_id="documentation",
            name="Documentation Agent",
            description="Generates evidence-backed architectural and module summaries from RAG + Intelligence.",
            owner_module="knowledge_engine",
            required_tools=["knowledge.retrieve_context", "model_router.generate"],
            depends_on=["project_analysis", "rag_discovery"],
        )
        self.toolbox = toolbox or get_shared_toolbox()

    @property
    def descriptor(self) -> AgentDescriptor:
        return self._descriptor

    async def run(self, agent_input: AgentInput) -> AgentOutput:
        intel = agent_input.context.get("intelligence_report") or {}
        retrieval = self.toolbox.knowledge.retrieve_context(
            agent_input.project_id,
            "architecture entry points configuration API routes",
            top_k=4,
        )
        base_summary = str(intel.get("architecture_summary") or "No intelligence summary available.")
        llm_res = await self.toolbox.model_router.generate(
            f"Summarize this verified codebase documentation concisely:\n{base_summary}\n"
            f"Citations: {[c.file_path for c in retrieval.citations]}",
            system_prompt="Only state facts directly present in the provided verified summary and citations.",
        )
        doc_text = llm_res["text"] if llm_res.get("available") else base_summary
        return AgentOutput(
            agent_id=self.descriptor.agent_id,
            status=AgentStatus.COMPLETED,
            project_id=agent_input.project_id,
            summary="Compiled grounded documentation summary from verified analysis and RAG citations.",
            artifacts={
                "documentation_markdown": doc_text,
                "llm_synthesized": bool(llm_res.get("available")),
                "citations": [c.model_dump(mode="json") for c in retrieval.citations],
            },
        )
