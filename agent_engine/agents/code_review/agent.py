"""Code Review specialist agent combining AST review findings with RAG context."""

from __future__ import annotations

from collections import Counter

from agent_engine.agents.base_specialist import (
    run_blocking,
    upstream_error_message,
    upstream_output,
)
from agent_engine.tools.shared_tools import SharedAgentToolbox, get_shared_toolbox
from shared.contracts.agent_interface import AgentDescriptor, AgentInput, AgentOutput, BaseAgent
from shared.enums import AgentStatus

REVIEW_CATEGORIES = frozenset(
    {"code_review", "code_quality", "duplicate_code", "refactoring", "syntax_error"}
)
SECURITY_CATEGORIES = frozenset(
    {
        "bandit_sast",
        "semgrep_sast",
        "secret_exposure",
        "dependency_vulnerability",
        "owasp_static_check",
    }
)


class CodeReviewAgent(BaseAgent):
    def __init__(self, toolbox: SharedAgentToolbox | None = None) -> None:
        self._descriptor = AgentDescriptor(
            agent_id="code_review",
            name="Code Review Agent",
            description="Summarizes AST review findings and retrieves supporting RAG citations.",
            owner_module="code_engine",
            required_tools=["code_engine.analyze_project", "knowledge.retrieve_context"],
            depends_on=["code_analysis", "rag_discovery"],
            run_after=["security"],
        )
        self.toolbox = toolbox or get_shared_toolbox()

    @property
    def descriptor(self) -> AgentDescriptor:
        return self._descriptor

    async def run(self, agent_input: AgentInput) -> AgentOutput:
        code_out = upstream_output(agent_input, "code_analysis")
        upstream_err = upstream_error_message(agent_input, "code_analysis")
        rag_err = upstream_error_message(agent_input, "rag_discovery")
        errors = [err for err in (upstream_err, rag_err) if err]

        review_findings = [
            f
            for f in code_out.get("findings", [])
            if isinstance(f, dict) and f.get("category") in REVIEW_CATEGORIES
        ]
        security_findings = [
            f
            for f in upstream_output(agent_input, "security").get("findings", [])
            if isinstance(f, dict) and f.get("category") in SECURITY_CATEGORIES
        ]
        category_counts = Counter(
            str(f.get("category")) for f in (*review_findings, *security_findings)
        )
        retrieval = await run_blocking(
            self.toolbox.knowledge.retrieve_context,
            agent_input.project_id,
            agent_input.instruction or "main application entry point and error handling",
            top_k=3,
        )
        status = AgentStatus.PARTIALLY_COMPLETED if errors else AgentStatus.COMPLETED
        return AgentOutput(
            agent_id=self.descriptor.agent_id,
            status=status,
            project_id=agent_input.project_id,
            errors=errors,
            summary=(
                f"Reviewed code with {len(review_findings)} quality/bug/duplication finding(s), "
                f"{len(security_findings)} security concern(s) and "
                f"{len(retrieval.citations)} grounded RAG citation(s)."
            ),
            artifacts={
                "review_findings": review_findings,
                "security_concerns": security_findings,
                "category_counts": dict(category_counts),
                "citations": [c.model_dump(mode="json") for c in retrieval.citations],
            },
            metadata={"warnings": list(retrieval.warnings)} if retrieval.warnings else {},
        )
