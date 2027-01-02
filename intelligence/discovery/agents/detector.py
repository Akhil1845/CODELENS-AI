"""AST-backed AI Agent and MCP framework discovery (Phase B complete).

Verified static analysis for six distinct matches:
    - ``LangGraph Orchestrator`` (``langgraph.*``)
    - ``LangChain AgentExecutor`` (``langchain.agents*``)
    - ``CrewAI`` (``crewai.*``)
    - ``AutoGen`` (``autogen_agentchat.*``, ``autogen_core.*``, ``autogen_ext.*``, legacy ``autogen``)
    - ``Model Context Protocol (MCP)`` (Python ``mcp``/``fastmcp``, JS/TS v1/split SDKs,
      and project-local MCP JSON configurations)
    - ``CodeLens BaseAgent Specialist`` (``shared.contracts.agent_interface.BaseAgent``)

Never executes repository code, launches MCP servers, or connects to external endpoints.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from intelligence.discovery.agents.crewai_autogen import (
    build_autogen_summary_details,
    build_crewai_summary_details,
    resolve_autogen_api_generation,
)
from intelligence.discovery.agents.mcp_config import parse_mcp_config_file
from intelligence.discovery.agents.mcp_jsts import analyze_jsts_mcp_file
from intelligence.discovery.agents.mcp_types import (
    build_mcp_summary_details,
    resolve_mcp_roles,
)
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


@dataclass(frozen=True)
class AgentDetectionDiagnostics:
    """Safe, non-secret coverage diagnostics emitted alongside agent/MCP matches."""

    python_files_scanned: int = 0
    python_parse_errors: int = 0
    python_parse_error_files: tuple[str, ...] = ()
    js_ts_files_scanned: int = 0
    mcp_config_parse_errors: int = 0
    mcp_config_error_files: tuple[str, ...] = ()


@dataclass(frozen=True)
class AgentDetectionResult:
    """Structured output returned by ``detect_agents_with_diagnostics``."""

    matches: list[TechnologyMatch] = field(default_factory=list)
    diagnostics: AgentDetectionDiagnostics = field(default_factory=AgentDetectionDiagnostics)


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
        framework_id="crewai",
        display_name="CrewAI",
        category="ai_agent_framework",
        dependency_names=("crewai",),
        active_note="Confirmed CrewAI agent/task/crew or decorator usage in source.",
    ),
    _AgentFrameworkSpec(
        framework_id="autogen",
        display_name="AutoGen",
        category="ai_agent_framework",
        dependency_names=("autogen-agentchat", "autogen-core", "autogen-ext", "pyautogen"),
        active_note="Confirmed AutoGen agent, team, runtime, subclass, or decorator usage in source.",
    ),
    _AgentFrameworkSpec(
        framework_id="mcp",
        display_name="Model Context Protocol (MCP)",
        category="ai_agent_framework",
        dependency_names=(
            "mcp",
            "fastmcp",
            "@modelcontextprotocol/sdk",
            "@modelcontextprotocol/server",
            "@modelcontextprotocol/client",
        ),
        active_note=(
            "Confirmed Model Context Protocol (MCP) server, client, capability registration, "
            "or transport constructs in source. Static evidence only; runtime execution is not verified."
        ),
    ),
    _AgentFrameworkSpec(
        framework_id="codelens_base_agent",
        display_name="CodeLens BaseAgent Specialist",
        category="ai_agent_implementation",
        dependency_names=(),
        active_note="Confirmed subclass of shared.contracts.agent_interface.BaseAgent.",
    ),
)

_MCP_MANIFEST_META: dict[str, tuple[str, str | None]] = {
    "mcp": ("mcp_python_sdk", None),
    "fastmcp": ("fastmcp_standalone", None),
    "@modelcontextprotocol/sdk": ("ts_sdk_v1", "v1_monolithic"),
    "@modelcontextprotocol/server": ("ts_split_server", "v2_split"),
    "@modelcontextprotocol/client": ("ts_split_client", "v2_split"),
}


def _index_manifest_dependencies(
    deps: list[DeclaredDependency],
    accumulators: dict[str, FrameworkAccumulator],
) -> None:
    dep_index: dict[str, list[DeclaredDependency]] = {}
    for dep in deps:
        base_norm = dep.normalized_name or normalize_package_name(dep.name, dep.ecosystem)
        keys = {
            base_norm,
            normalize_package_name(dep.name, "python") if dep.ecosystem == "python" else base_norm,
            dep.name.strip().lower(),
        }
        for key in keys:
            if key:
                dep_index.setdefault(key, []).append(dep)

    for spec in _FRAMEWORK_SPECS:
        acc = accumulators[spec.framework_id]
        for dep_name in spec.dependency_names:
            is_scoped_npm = dep_name.startswith("@")
            lookup_keys = (
                (dep_name.strip().lower(),)
                if is_scoped_npm
                else (
                    normalize_package_name(dep_name, "python"),
                    dep_name.strip().lower(),
                )
            )
            for key in lookup_keys:
                for dep in dep_index.get(key, []):
                    if is_scoped_npm and dep.ecosystem != "npm":
                        continue
                    if not is_scoped_npm and dep.ecosystem not in {"python", "unknown"}:
                        continue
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
                    ev_details: dict[str, Any] = {
                        "framework": spec.framework_id,
                        "detection_method": "manifest_dependency",
                        "evidence_kind": "manifest",
                        "ecosystem": dep.ecosystem,
                        "normalized_name": dep_norm,
                        "group": dep.group,
                    }
                    if spec.framework_id == "autogen":
                        if dep_norm == "pyautogen":
                            acc.autogen.manifest_generations.add("v0_2")
                            ev_details["api_generation"] = "v0_2"
                        elif dep_norm in {"autogen-agentchat", "autogen-core", "autogen-ext"}:
                            acc.autogen.manifest_generations.add("v0_4_plus")
                            ev_details["api_generation"] = "v0_4_plus"
                    elif spec.framework_id == "mcp":
                        meta = _MCP_MANIFEST_META.get(dep_norm)
                        if meta is not None:
                            sdk_var, api_gen = meta
                            acc.mcp.manifest_sdk_variants.add(sdk_var)
                            ev_details["sdk_variant"] = sdk_var
                            if api_gen:
                                acc.mcp.manifest_api_generations.add(api_gen)
                                ev_details["api_generation"] = api_gen
                        acc.mcp.detection_methods.add("manifest_dependency")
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
                            details=ev_details,
                        ),
                        f"manifest:{dep_norm}:{dep.group}",
                    )
        # Related companion package: record metadata without treating it as standalone CrewAI proof.
        if spec.framework_id == "crewai":
            for dep in dep_index.get("crewai-tools", []):
                if dep.ecosystem in {"python", "unknown"}:
                    acc.crewai.related_packages.add(
                        dep.normalized_name or normalize_package_name(dep.name, dep.ecosystem)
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
    elif spec.framework_id == "crewai":
        details.update(build_crewai_summary_details(acc.crewai))
    elif spec.framework_id == "autogen":
        details.update(build_autogen_summary_details(acc.autogen))
    elif spec.framework_id == "mcp":
        details.update(
            build_mcp_summary_details(
                acc.mcp,
                status_value=status.value,
                py_parse_failures=py_parse_failures,
            )
        )
        details["dynamic_constructs_count"] = (
            acc.dynamic_constructs_count + acc.mcp.js_ts_dynamic_count
        )
    elif spec.framework_id == "codelens_base_agent":
        details["subclasses"] = acc.base_agent_subclasses
    return details


def detect_agents_with_diagnostics(
    files: list[ScannedFile], deps: list[DeclaredDependency]
) -> AgentDetectionResult:
    """Identify AI agent and MCP frameworks and return safe scan diagnostics."""
    accumulators: dict[str, FrameworkAccumulator] = {
        spec.framework_id: FrameworkAccumulator() for spec in _FRAMEWORK_SPECS
    }
    py_files_scanned = 0
    py_parse_failures = 0
    py_parse_error_files: list[str] = []
    js_ts_files_scanned = 0
    mcp_acc = accumulators["mcp"]

    for f in files:
        if not f.is_readable or f.scan_status != "scanned":
            continue
        ext = f.extension.lower()
        if ext == ".py":
            py_files_scanned += 1
            if not analyze_python_agent_file(f, accumulators):
                py_parse_failures += 1
                if len(py_parse_error_files) < 20:
                    py_parse_error_files.append(f.relative_path)
            continue
        if analyze_jsts_mcp_file(
            f,
            mcp=mcp_acc.mcp,
            add_active=mcp_acc.add_active,
            add_import=mcp_acc.add_import,
        ):
            js_ts_files_scanned += 1
            continue
        parse_mcp_config_file(f, mcp=mcp_acc.mcp, add_config=mcp_acc.add_config)

    mcp_acc.mcp.source_parse_errors = py_parse_failures
    _index_manifest_dependencies(deps, accumulators)

    matches: list[TechnologyMatch] = []
    for spec in _FRAMEWORK_SPECS:
        acc = accumulators[spec.framework_id]
        if not (acc.active_evidence or acc.import_evidence or acc.config_evidence):
            continue

        if acc.active_evidence:
            status = EvidenceStatus.SOURCE_CONFIRMED
            evidence = acc.active_evidence + acc.import_evidence[:2] + acc.config_evidence[:4]
            note = spec.active_note
        elif acc.import_evidence:
            status = EvidenceStatus.INFERRED
            evidence = acc.import_evidence[:MAX_IMPORT_EVIDENCE] + acc.config_evidence[:2]
            note = (
                "Framework import observed in source without confirmed graph, agent, "
                "server/client, or subclass implementation."
            )
        else:
            status = EvidenceStatus.CONFIGURATION_CONFIRMED
            config_limit = 10 if spec.framework_id == "mcp" else MAX_CONFIG_EVIDENCE
            evidence = acc.config_evidence[:config_limit]
            if spec.framework_id == "mcp" and acc.mcp.configured_servers:
                note = (
                    "Configured in project-local MCP configuration file(s) and/or dependency "
                    "manifest(s); no active server/client source implementation confirmed. "
                    "Configuration alone does not verify runtime startup or connectivity."
                )
            else:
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
        elif spec.framework_id == "crewai" and status == EvidenceStatus.SOURCE_CONFIRMED:
            cd = acc.crewai
            proc = ", ".join(sorted(cd.process_types)) or "unspecified"
            extra_notes.append(
                f"Observed {cd.agent_count} agent(s), {cd.task_count} task(s), "
                f"{cd.crew_count} crew(s), {cd.crew_base_count} CrewBase class(es); "
                f"process: {proc}."
            )
        elif spec.framework_id == "autogen" and status == EvidenceStatus.SOURCE_CONFIRMED:
            ad = acc.autogen
            gen_label = resolve_autogen_api_generation(ad) or "unspecified"
            extra_notes.append(
                f"API generation: {gen_label}; observed {ad.agent_count} agent(s), "
                f"{ad.subclass_count} subclass(es), {ad.team_count} team(s)."
            )
        elif spec.framework_id == "mcp":
            md = acc.mcp
            primary_role, _roles = resolve_mcp_roles(md)
            transports = ", ".join(sorted(md.transport_types)) or "unspecified"
            extra_notes.append(
                f"Role: {primary_role}; servers={md.server_count}, clients={md.client_count}, "
                f"tools={md.tool_registration_count}, resources={md.resource_registration_count}, "
                f"prompts={md.prompt_registration_count}, "
                f"configured_servers={len(md.configured_servers)}; transports: {transports}."
            )
            if md.config_parse_errors > 0:
                extra_notes.append(
                    f"{md.config_parse_errors} MCP configuration file(s) could not be parsed cleanly."
                )
        total_dynamic = acc.dynamic_constructs_count + (
            acc.mcp.js_ts_dynamic_count if spec.framework_id == "mcp" else 0
        )
        if total_dynamic > 0:
            extra_notes.append(
                f"Observed {total_dynamic} dynamic/unresolved construct(s)."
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

    diagnostics = AgentDetectionDiagnostics(
        python_files_scanned=py_files_scanned,
        python_parse_errors=py_parse_failures,
        python_parse_error_files=tuple(py_parse_error_files),
        js_ts_files_scanned=js_ts_files_scanned,
        mcp_config_parse_errors=mcp_acc.mcp.config_parse_errors,
        mcp_config_error_files=tuple(mcp_acc.mcp.config_error_files),
    )
    return AgentDetectionResult(matches=matches, diagnostics=diagnostics)


def detect_agents(
    files: list[ScannedFile], deps: list[DeclaredDependency]
) -> list[TechnologyMatch]:
    """Identify AI agent and MCP frameworks strictly via verified static evidence."""
    return detect_agents_with_diagnostics(files, deps).matches
