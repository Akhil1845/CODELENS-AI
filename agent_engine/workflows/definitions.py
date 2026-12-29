"""Standard workflow definitions executed by the central LangGraph orchestrator."""

from __future__ import annotations

from shared.exceptions import ValidationError

DEFAULT_ANALYSIS_WORKFLOW: tuple[str, ...] = (
    "project_analysis",
    "technology_detection",
    "llm_discovery",
    "agent_discovery",
    "rag_discovery",
    "code_analysis",
    "security",
    "testing",
    "devops",
    "code_review",
    "refactoring",
    "documentation",
)

DISCOVERY_FANOUT_AGENTS: tuple[str, ...] = (
    "technology_detection",
    "llm_discovery",
    "agent_discovery",
    "rag_discovery",
)

PARALLEL_SPECIALISTS: tuple[str, ...] = (
    "code_analysis",
    "security",
    "testing",
    "devops",
)

DEPENDENT_SPECIALISTS: tuple[str, ...] = (
    "debugging",
    "code_review",
    "refactoring",
    "documentation",
    "project_generation",
    "code_generation",
)

NAMED_WORKFLOWS: dict[str, tuple[str, ...]] = {
    "full_analysis": DEFAULT_ANALYSIS_WORKFLOW,
    "project_analysis": ("project_analysis",),
    "architecture_review": (
        "project_analysis",
        "technology_detection",
        "llm_discovery",
        "agent_discovery",
        "code_analysis",
    ),
    "code_review": ("project_analysis", "rag_discovery", "code_analysis", "code_review", "refactoring"),
    "debugging": ("project_analysis", "code_analysis", "debugging"),
    "security_audit": ("project_analysis", "security"),
    "testing": ("project_analysis", "testing"),
    "rag_assistant": ("project_analysis", "rag_discovery"),
    "documentation": ("project_analysis", "rag_discovery", "documentation"),
    "project_generation": ("project_generation",),
    "code_generation": ("project_analysis", "rag_discovery", "code_generation"),
    "bug_fix": (
        "project_analysis",
        "rag_discovery",
        "code_analysis",
        "debugging",
        "code_review",
        "code_generation",
        "testing",
    ),
    "deployment_readiness": ("project_analysis", "devops", "security", "testing"),
}


def resolve_workflow_agents(workflow_name: str) -> list[str]:
    """Return the agent ID list for a named workflow or raise ValidationError."""
    key = workflow_name.strip().lower()
    if key not in NAMED_WORKFLOWS:
        available = ", ".join(sorted(NAMED_WORKFLOWS))
        raise ValidationError(
            f"Unknown workflow '{workflow_name}'. Available workflows: {available}."
        )
    return list(NAMED_WORKFLOWS[key])
