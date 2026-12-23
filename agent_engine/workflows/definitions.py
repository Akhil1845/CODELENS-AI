"""Standard workflow definitions executed by the central LangGraph orchestrator."""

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
)
