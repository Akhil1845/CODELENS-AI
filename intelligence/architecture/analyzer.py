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
    architecture_flow_count: int = 0,
    cycle_count: int = 0,
    layer_violation_count: int = 0,
    pattern_names: tuple[str, ...] = (),
) -> str:
    """Construct a factual, non-speculative architecture summary from observed evidence."""
    lang_names = ", ".join(m.name for m in languages) or "none detected"
    web_fws = [m for m in frameworks if m.category == "framework"]
    api_clients = [m for m in frameworks if m.category == "api_client"]
    api_specs = [m for m in frameworks if m.category == "api_spec"]
    auth_mechs = [m for m in frameworks if m.category in {"authentication", "authorization"}]
    testing_fws = [m for m in frameworks if m.category == "testing_framework"]
    test_struct = [m for m in frameworks if m.category == "test_structure"]
    sec_posture = [m for m in frameworks if m.category == "security_posture"]
    crypto_mechs = [m for m in frameworks if m.category == "cryptography"]

    db_engines = [m for m in databases if m.category not in {"orm", "odm", "database_schema", "database_migration"}]
    orms = [m for m in databases if m.category in {"orm", "odm"}]

    fw_names = ", ".join(f"{m.name} ({m.status.value})" for m in web_fws) or "none detected"
    db_names = ", ".join(f"{m.name} ({m.status.value})" for m in db_engines) or "none detected"
    llm_names = ", ".join(f"{m.name} ({m.status.value})" for m in llms) or "none detected"
    agent_names = ", ".join(f"{m.name} ({m.status.value})" for m in agents) or "none detected"
    rag_names = ", ".join(f"{m.name} ({m.status.value})" for m in rag_components) or "none detected"
    infra_names = ", ".join(m.name for m in infrastructure) or "none detected"

    base = (
        f"Inspected {file_count} files ({total_lines} lines). "
        f"Languages: {lang_names}. Frameworks: {fw_names}. "
        f"Databases: {db_names}. API endpoints detected: {len(apis)}. "
        f"LLM integrations: {llm_names}. Agents: {agent_names}. "
        f"RAG components: {rag_names}. Infrastructure configs: {infra_names}."
    )
    extras: list[str] = []
    if api_clients:
        extras.append(f"Outbound API clients: {', '.join(m.name for m in api_clients)}.")
    if api_specs:
        extras.append(f"API specs: {', '.join(m.name for m in api_specs)}.")
    if orms:
        extras.append(f"ORMs/ODMs: {', '.join(m.name for m in orms)}.")
    if auth_mechs:
        extras.append(f"Auth architecture: {', '.join(m.name for m in auth_mechs)}.")
    if testing_fws or test_struct:
        test_summary = ", ".join(m.name for m in testing_fws) or "structure detected"
        extras.append(f"Testing: {test_summary}.")
    if sec_posture:
        extras.append(f"Security posture: {', '.join(m.name for m in sec_posture)}.")
    if crypto_mechs:
        extras.append(f"Cryptography/hashing: {', '.join(m.name for m in crypto_mechs)}.")
    if architecture_flow_count > 0:
        extras.append(f"Static architecture flows traced: {architecture_flow_count}.")
    if pattern_names:
        extras.append(f"Architecture patterns: {', '.join(pattern_names)}.")
    if cycle_count > 0:
        extras.append(f"Circular dependencies detected: {cycle_count}.")
    if layer_violation_count > 0:
        extras.append(f"Potential layer violations: {layer_violation_count}.")
    return f"{base} {' '.join(extras)}" if extras else base
