"""AST-backed AI Agent framework discovery (Phase B2.1).

Replaces broad regex rules with verified Python import/binding AST analysis for:
    - ``LangGraph Orchestrator`` (``langgraph.*``)
    - ``LangChain AgentExecutor`` (``langchain.agents*``)
    - ``CodeLens BaseAgent Specialist`` (``shared.contracts.agent_interface.BaseAgent``)

CrewAI, AutoGen, and MCP discovery are deferred to Phases B2.2 and B2.3.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from intelligence.discovery.agents.python_analyzer import (
    MAX_CONFIG_EVIDENCE,
    MAX_IMPORT_EVIDENCE,
    FrameworkAccumulator,
    GraphRecord,
    analyze_python_agent_file,
)
from intelligence.evidence.collector import (
    format_evidence_source,
    normalize_line_number,
    sanitize_snippet,
)
from intelligence.repository.scanner import ScannedFile
from intelligence.scanners.manifest_parser import DeclaredDependency, normalize_package_name
from shared.enums import EvidenceStatus
from shared.schemas import EvidenceItem, TechnologyMatch


@dataclass(frozen=True)
class _AgentFrameworkSpec:
    framework_id: str
    display_name: str
    category: str
    dependency_names: tuple[str, ...]
    active_note: str


_FRAMEWORK_SPECS: tuple[_AgentFrameworkSpec, ...] = (
    _AgentFrameworkSpec(
        framework_id="langgraph",
        display_name="LangGraph Orchestrator",
        category="ai_agent_framework",
        dependency_names=(
            "langgraph",
            "langgraph-prebuilt",
            "langgraph-checkpoint",
            "langgraph-checkpoint-sqlite",
            "langgraph-checkpoint-postgres",
        ),
        active_note="Confirmed LangGraph stateful graph or prebuilt agent constructs in source.",
    ),
    _AgentFrameworkSpec(
        framework_id="langchain",
        display_name="LangChain AgentExecutor",
        category="ai_agent_framework",
        dependency_names=("langchain",),
        active_note="Confirmed LangChain AgentExecutor or agent-factory usage in source.",
    ),
    _AgentFrameworkSpec(
        framework_id="codelens_base_agent",
        display_name="CodeLens BaseAgent Specialist",
        category="ai_agent_implementation",
        dependency_names=(),
        active_note="Confirmed subclass of shared.contracts.agent_interface.BaseAgent.",
    ),
)


def _index_manifest_dependencies(
    deps: list[DeclaredDependency],
    accumulators: dict[str, FrameworkAccumulator],
) -> None:
    dep_index: dict[str, list[DeclaredDependency]] = {}
    for dep in deps:
        base_norm = dep.normalized_name or normalize_package_name(dep.name, dep.ecosystem)
        keys = {base_norm, normalize_package_name(dep.name, "python"), dep.name.strip().lower()}
        for key in keys:
            if key:
                dep_index.setdefault(key, []).append(dep)

    for spec in _FRAMEWORK_SPECS:
        acc = accumulators[spec.framework_id]
        for dep_name in spec.dependency_names:
            lookup_keys = (
                normalize_package_name(dep_name, "python"),
                dep_name.strip().lower(),
            )
            for key in lookup_keys:
                for dep in dep_index.get(key, []):
                    dep_norm = dep.normalized_name or normalize_package_name(
                        dep.name, dep.ecosystem
                    )
                    dep_line_no = normalize_line_number(dep.line_number)
                    dedup_key = (
                        dep.ecosystem,
                        dep_norm,
                        dep.manifest_file,
                        dep_line_no,
                        dep.group,
                    )
                    if dedup_key in acc.seen_dep_keys:
                        continue
                    acc.seen_dep_keys.add(dedup_key)
                    acc.add_config(
                        EvidenceItem(
                            source=format_evidence_source(dep.manifest_file, dep_line_no),
                            file_path=dep.manifest_file,
                            line_start=dep_line_no,
                            line_end=dep_line_no,
                            snippet=sanitize_snippet(f"{dep.name} {dep.version or ''}".strip()),
                            status=EvidenceStatus.CONFIGURATION_CONFIRMED,
                            confidence=0.9,
                            collector="agent_detector",
                            details={
                                "framework": spec.framework_id,
                                "detection_method": "manifest_dependency",
                                "evidence_kind": "manifest",
                                "ecosystem": dep.ecosystem,
                                "normalized_name": dep_norm,
                                "group": dep.group,
                            },
                        ),
                        f"manifest:{dep_norm}:{dep.group}",
                    )


def _serialize_graph(rec: GraphRecord) -> dict[str, Any]:
    return {
        "graph_name": rec.graph_name,
        "graph_kind": rec.graph_kind,
        "state_schema": rec.state_schema,
        "schema_details": rec.schema_details,
        "file_path": rec.file_path,
        "line_start": rec.line_start,
        "nodes": rec.nodes,
        "edges": rec.edges,
        "conditional_edges": rec.conditional_edges,
        "checkpointer": rec.checkpointer,
        "checkpointer_dynamic": rec.checkpointer_dynamic,
        "compiled": rec.compiled,
        "compile_line": rec.compile_line,
        "interrupt_before_present": rec.interrupt_before_present,
        "interrupt_after_present": rec.interrupt_after_present,
    }


def _build_summary_details(
    spec: _AgentFrameworkSpec,
    acc: FrameworkAccumulator,
    *,
    status: EvidenceStatus,
    py_parse_failures: int,
) -> dict[str, Any]:
    details: dict[str, Any] = {
        "framework": spec.framework_id,
        "dynamic_constructs_count": acc.dynamic_constructs_count,
        "ambiguous_constructs_count": acc.ambiguous_constructs_count,
    }
    if py_parse_failures > 0:
        details["source_parse_errors"] = py_parse_failures
        details["source_verification"] = (
            status.value if status == EvidenceStatus.SOURCE_CONFIRMED else "unknown"
        )
    else:
        details["source_verification"] = status.value

    if spec.framework_id == "langgraph":
        primary = acc.graphs[0] if acc.graphs else None
        details.update(
            {
                "graph_name": primary.graph_name if primary else None,
                "graph_kind": primary.graph_kind if primary else None,
                "state_schema": primary.state_schema if primary else None,
                "nodes": primary.nodes if primary else [],
                "edges": primary.edges if primary else [],
                "conditional_edges": primary.conditional_edges if primary else [],
                "checkpointer": primary.checkpointer if primary else None,
                "compiled": primary.compiled if primary else False,
                "graphs": [_serialize_graph(g) for g in acc.graphs],
                "graph_count": len(acc.graphs),
                "tool_nodes": acc.tool_nodes,
                "prebuilt_agents": acc.prebuilt_agents,
                "type_primitives": acc.type_primitives,
                "state_schemas": acc.state_schemas,
            }
        )
    elif spec.framework_id == "langchain":
        details["agent_calls"] = acc.langchain_calls
    elif spec.framework_id == "codelens_base_agent":
        details["subclasses"] = acc.base_agent_subclasses
    return details


def detect_agents(
    files: list[ScannedFile], deps: list[DeclaredDependency]
) -> list[TechnologyMatch]:
    """Identify AI agent frameworks strictly via verified AST bindings and manifest evidence."""
    accumulators: dict[str, FrameworkAccumulator] = {
        spec.framework_id: FrameworkAccumulator() for spec in _FRAMEWORK_SPECS
    }
    py_parse_failures = 0

    for f in files:
        if not f.is_readable or f.scan_status != "scanned":
            continue
        if f.extension.lower() != ".py":
            continue
        if not analyze_python_agent_file(f, accumulators):
            py_parse_failures += 1

    _index_manifest_dependencies(deps, accumulators)

    matches: list[TechnologyMatch] = []
    for spec in _FRAMEWORK_SPECS:
        acc = accumulators[spec.framework_id]
        if not (acc.active_evidence or acc.import_evidence or acc.config_evidence):
            continue

        if acc.active_evidence:
            status = EvidenceStatus.SOURCE_CONFIRMED
            evidence = acc.active_evidence + acc.import_evidence[:2] + acc.config_evidence[:2]
            note = spec.active_note
        elif acc.import_evidence:
            status = EvidenceStatus.INFERRED
            evidence = acc.import_evidence[:MAX_IMPORT_EVIDENCE] + acc.config_evidence[:2]
            note = (
                "Framework import observed in source without confirmed graph, agent, "
                "or subclass implementation."
            )
        else:
            status = EvidenceStatus.CONFIGURATION_CONFIRMED
            evidence = acc.config_evidence[:MAX_CONFIG_EVIDENCE]
            note = (
                "Declared in dependency manifest; no active source implementation confirmed."
            )

        extra_notes: list[str] = []
        if spec.framework_id == "langgraph" and acc.graphs:
            total_nodes = sum(len(g.nodes) for g in acc.graphs)
            total_edges = sum(len(g.edges) + len(g.conditional_edges) for g in acc.graphs)
            extra_notes.append(
                f"Discovered {len(acc.graphs)} graph(s), {total_nodes} node(s), "
                f"and {total_edges} edge(s)."
            )
        if acc.dynamic_constructs_count > 0:
            extra_notes.append(
                f"Observed {acc.dynamic_constructs_count} dynamic/unresolved construct(s)."
            )
        if acc.ambiguous_constructs_count > 0:
            extra_notes.append(
                f"Skipped {acc.ambiguous_constructs_count} operation(s) on ambiguous binding(s)."
            )
        if py_parse_failures > 0 and status != EvidenceStatus.SOURCE_CONFIRMED:
            extra_notes.append(
                f"{py_parse_failures} Python file(s) failed AST parsing; "
                "source verification may be incomplete."
            )

        if evidence:
            summary_details = _build_summary_details(
                spec,
                acc,
                status=status,
                py_parse_failures=py_parse_failures,
            )
            enriched = {**evidence[0].details, **summary_details}
            evidence[0] = evidence[0].model_copy(update={"details": enriched})

        if extra_notes:
            note = f"{note} {' '.join(extra_notes)}"

        matches.append(
            TechnologyMatch(
                name=spec.display_name,
                category=spec.category,
                status=status,
                evidence=evidence,
                notes=note,
            )
        )
    return matches
