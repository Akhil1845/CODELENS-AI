"""Architecture synthesizer summarizing verified project layers."""

from __future__ import annotations

from shared.schemas import TechnologyMatch


def summarize_architecture(
    *,
    file_count: int,
    total_lines: int,
    languages: list[TechnologyMatch],
    frameworks: list[TechnologyMatch],
    databases: list[TechnologyMatch],
    apis: list[TechnologyMatch],
    llms: list[TechnologyMatch],
    agents: list[TechnologyMatch],
    rag_components: list[TechnologyMatch],
    infrastructure: list[TechnologyMatch],
) -> str:
    """Construct a factual, non-speculative architecture summary from observed evidence."""
    lang_names = ", ".join(m.name for m in languages) or "none detected"
    fw_names = ", ".join(f"{m.name} ({m.status.value})" for m in frameworks) or "none detected"
    db_names = ", ".join(f"{m.name} ({m.status.value})" for m in databases) or "none detected"
    llm_names = ", ".join(f"{m.name} ({m.status.value})" for m in llms) or "none detected"
    agent_names = ", ".join(f"{m.name} ({m.status.value})" for m in agents) or "none detected"
    rag_names = ", ".join(f"{m.name} ({m.status.value})" for m in rag_components) or "none detected"
    infra_names = ", ".join(m.name for m in infrastructure) or "none detected"

    return (
        f"Inspected {file_count} files ({total_lines} lines). "
        f"Languages: {lang_names}. Frameworks: {fw_names}. "
        f"Databases: {db_names}. API endpoints detected: {len(apis)}. "
        f"LLM integrations: {llm_names}. Agents: {agent_names}. "
        f"RAG components: {rag_names}. Infrastructure configs: {infra_names}."
    )
