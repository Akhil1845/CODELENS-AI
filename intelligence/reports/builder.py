"""Evidence-backed intelligence report builder."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from intelligence.architecture.module_graph import TypedArchitectureGraph
from intelligence.architecture.relationships import ArchitectureGraph
from intelligence.cache.store import CacheStatistics
from intelligence.discovery.dependencies.usage_analyzer import DependencyUsageReport
from intelligence.evidence.collector import format_evidence_source, normalize_line_number
from shared.enums import EvidenceStatus, SeverityLevel
from shared.schemas import EvidenceItem, Finding, IntelligenceReport, TechnologyMatch

_MAX_NOTABLE_DEPENDENCY_FINDINGS = 5
_MAX_UNDECLARED_PREVIEW = 20
_MAX_INTERNAL_MODULES_PREVIEW = 30
_MAX_SUMMARY_EVIDENCE_ITEMS = 10
_MAX_COVERAGE_DIAGNOSTICS = 20


@dataclass(frozen=True)
class AnalysisCoverage:
    """Safe, non-secret repository coverage summary distinguishing failure categories."""

    python_files_scanned: int = 0
    python_parse_errors: int = 0
    python_parse_error_files: tuple[tuple[str, int | None, str], ...] = ()
    js_ts_files_scanned: int = 0
    mcp_config_parse_errors: int = 0
    mcp_config_error_files: tuple[str, ...] = ()
    api_spec_parse_errors: int = 0
    api_spec_error_files: tuple[str, ...] = ()
    schema_parse_errors: int = 0
    schema_error_files: tuple[str, ...] = ()
    infra_parse_errors: int = 0
    infra_error_files: tuple[str, ...] = ()
    test_parse_errors: int = 0
    test_error_files: tuple[str, ...] = ()
    tfvars_files_excluded: int = 0
    scanner_errors: int = 0
    scanner_error_reasons: dict[str, int] = field(default_factory=dict)
    scanner_error_files: tuple[tuple[str, str], ...] = ()
    excluded_files_count: int = 0
    excluded_file_reasons: dict[str, int] = field(default_factory=dict)
    unsupported_files_count: int = 0
    unsupported_code_languages: tuple[str, ...] = ()
    ignored_directories_count: int = 0
    usage_analysis_failed: bool = False


def _extract_usage_summary(match: TechnologyMatch) -> tuple[EvidenceItem | None, dict[str, Any] | None]:
    for ev in match.evidence:
        if ev.collector == "dependency_usage_summary":
            return ev, ev.details
    return None, None


def _is_real_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _compute_total_observed_references(
    dep_summaries: list[tuple[TechnologyMatch, EvidenceItem, dict[str, Any]]],
    usage_report: DependencyUsageReport | None,
) -> tuple[int, bool]:
    """Sum project-level observed references once across manifests and shared imports."""
    seen_refs: dict[
        tuple[
            str,
            str | None,
            int | None,
            Any,
            Any,
            Any,
            Any,
            Any,
            Any,
        ],
        int,
    ] = {}

    if usage_report is not None:
        for rec in usage_report.dependencies:
            for imp in rec.matched_imports:
                if not _is_real_int(imp.reference_count):
                    continue
                assert imp.reference_count is not None
                rec_key = (
                    rec.ecosystem,
                    imp.file_path,
                    imp.line_number,
                    imp.statement_type,
                    imp.imported_module,
                    imp.imported_symbol,
                    imp.bound_name,
                    imp.alias,
                    imp.level,
                )
                seen_refs.setdefault(rec_key, imp.reference_count)
        return sum(seen_refs.values()), bool(seen_refs)

    # Standalone fallback when usage_report is not supplied.
    has_truncated = any(bool(details.get("evidence_truncated")) for _, _, details in dep_summaries)
    if has_truncated:
        per_pkg_max: dict[tuple[str, str], int] = {}
        for match, _, details in dep_summaries:
            raw_ref = details.get("total_references")
            if not isinstance(raw_ref, int) or isinstance(raw_ref, bool):
                continue
            pkg_key = (
                str(details.get("ecosystem", "")),
                str(details.get("normalized_name", match.name.lower())),
            )
            prev = per_pkg_max.get(pkg_key)
            if prev is None or raw_ref > prev:
                per_pkg_max[pkg_key] = raw_ref
        return sum(per_pkg_max.values()), bool(per_pkg_max)

    for match, _, details in dep_summaries:
        eco = str(details.get("ecosystem", ""))
        for ev in match.evidence:
            if ev.collector != "dependency_usage_analyzer":
                continue
            det = ev.details
            raw_ref = det.get("reference_count")
            if not isinstance(raw_ref, int) or isinstance(raw_ref, bool):
                continue
            ev_key = (
                eco,
                ev.file_path,
                ev.line_start,
                det.get("statement_type"),
                det.get("imported_module"),
                det.get("imported_symbol"),
                det.get("bound_name"),
                det.get("alias"),
                det.get("level", 0),
            )
            seen_refs.setdefault(ev_key, raw_ref)
    return sum(seen_refs.values()), bool(seen_refs)


def _build_dependency_usage_findings(
    report: IntelligenceReport,
    usage_report: DependencyUsageReport | None,
) -> list[Finding]:
    """Emit one bounded summary finding and up to 5 notable dependency-usage findings."""
    dep_summaries: list[tuple[TechnologyMatch, EvidenceItem, dict[str, Any]]] = []
    for match in report.dependencies:
        ev, details = _extract_usage_summary(match)
        if ev is not None and details is not None:
            dep_summaries.append((match, ev, details))

    if not dep_summaries and (
        usage_report is None
        or (
            not usage_report.undeclared_third_party_imports
            and usage_report.files_analyzed == 0
            and usage_report.files_failed == 0
        )
    ):
        return []

    usage_counts: Counter[str] = Counter()
    ambiguous_matches: list[tuple[TechnologyMatch, EvidenceItem, dict[str, Any]]] = []
    imported_not_ref_matches: list[tuple[TechnologyMatch, EvidenceItem, dict[str, Any]]] = []

    for match, ev, details in dep_summaries:
        status_label = str(details.get("usage_status", "unknown"))
        usage_counts[status_label] += 1
        if status_label == "unknown" or bool(details.get("is_ambiguous")):
            ambiguous_matches.append((match, ev, details))
        elif status_label == "imported_not_referenced":
            imported_not_ref_matches.append((match, ev, details))

    total_obs_refs, has_known_refs = _compute_total_observed_references(
        dep_summaries, usage_report
    )

    counts_dict = dict(sorted(usage_counts.items()))
    summary_parts = [f"{k}={v}" for k, v in counts_dict.items()]
    summary_clause = ", ".join(summary_parts) if summary_parts else "none"
    refs_clause = f" Total observed references: {total_obs_refs}." if has_known_refs else ""

    files_analyzed = usage_report.files_analyzed if usage_report is not None else None
    files_failed = usage_report.files_failed if usage_report is not None else None
    undeclared_imports = (
        usage_report.undeclared_third_party_imports if usage_report is not None else []
    )
    internal_modules = usage_report.internal_modules if usage_report is not None else []

    extra_clause = ""
    if usage_report is not None:
        extra_clause = (
            f" Analyzed {usage_report.files_analyzed} source file(s)"
            f" ({usage_report.files_failed} failed);"
            f" undeclared third-party imports: {len(undeclared_imports)}."
        )

    description = (
        f"Dependency usage summary across {len(dep_summaries)} manifest match(es): "
        f"{summary_clause}.{refs_clause}{extra_clause} "
        "Static evidence only: runtime execution is not verified, and "
        "not_observed or imported_not_referenced do not prove a dependency is unused."
    )

    confirmed_count = (
        usage_counts.get("referenced", 0)
        + usage_counts.get("imported", 0)
        + usage_counts.get("imported_not_referenced", 0)
    )
    if confirmed_count > 0:
        summary_status = EvidenceStatus.SOURCE_CONFIRMED
    elif usage_counts.get("unknown", 0) > 0:
        summary_status = EvidenceStatus.UNKNOWN
    else:
        summary_status = EvidenceStatus.CONFIGURATION_CONFIRMED

    summary_metadata: dict[str, Any] = {
        "usage_counts": counts_dict,
        "record_summary_counts": dict(usage_report.summary_counts) if usage_report is not None else {},
        "total_dependency_matches": len(report.dependencies),
        "total_observed_references": total_obs_refs if has_known_refs else None,
        "files_analyzed": files_analyzed,
        "files_failed": files_failed,
        "internal_modules_count": len(internal_modules) if usage_report is not None else None,
        "internal_modules_preview": list(internal_modules[:_MAX_INTERNAL_MODULES_PREVIEW]),
        "undeclared_third_party_count": (
            len(undeclared_imports) if usage_report is not None else None
        ),
        "undeclared_third_party_preview": [
            {
                "file_path": imp.file_path,
                "line_number": imp.line_number,
                "imported_module": imp.imported_module,
                "top_level_module": imp.top_level_module,
                "statement_type": imp.statement_type,
                "reference_count": imp.reference_count,
            }
            for imp in undeclared_imports[:_MAX_UNDECLARED_PREVIEW]
        ],
        "ambiguous_or_unknown_count": len(ambiguous_matches),
        "imported_not_referenced_count": len(imported_not_ref_matches),
        "note": (
            "Static analysis only; runtime execution is not verified. "
            "not_observed and imported_not_referenced do not prove a dependency is unused."
        ),
    }

    # Include the aggregate summary inside evidence JSON too so FindingRecord retains it.
    summary_evidence: list[EvidenceItem] = [
        EvidenceItem(
            source="dependency_usage_summary",
            snippet=None,
            status=summary_status,
            confidence=1.0 if confirmed_count > 0 else (0.5 if usage_counts else 0.0),
            collector="dependency_usage_summary",
            details=summary_metadata,
        )
    ]
    for _match, ev, _details in dep_summaries[: _MAX_SUMMARY_EVIDENCE_ITEMS - 1]:
        summary_evidence.append(ev)

    findings: list[Finding] = [
        Finding(
            id=f"{report.project_id}:intel:dependency_usage_summary",
            title="Dependency usage analysis summary",
            description=description,
            category="dependency_usage",
            severity=SeverityLevel.INFO,
            evidence_status=summary_status,
            evidence=summary_evidence,
            metadata=summary_metadata,
        )
    ]

    notable = (ambiguous_matches + imported_not_ref_matches)[:_MAX_NOTABLE_DEPENDENCY_FINDINGS]
    for idx, (match, summary_ev, details) in enumerate(notable):
        status_label = str(details.get("usage_status", "unknown"))
        is_ambig = bool(details.get("is_ambiguous"))
        if status_label == "imported_not_referenced" and not is_ambig:
            title = f"Dependency imported without observed references: {match.name}"
            desc = (
                f"{match.name} has static import statement(s) in source code with no further "
                "reference observed for the bound name(s). This does not prove the dependency "
                "is unused (it may be imported for side effects, re-exported, or loaded dynamically)."
            )
        else:
            title = f"Dependency usage needs review: {match.name}"
            desc = match.notes or (
                f"{match.name} has unknown or ambiguous static dependency usage mapping."
            )

        notable_ev = [
            ev for ev in match.evidence if ev.collector in {"dependency_usage_summary", "dependency_usage_analyzer"}
        ][:5] or [summary_ev]
        findings.append(
            Finding(
                id=f"{report.project_id}:intel:dependency_usage:{idx}",
                title=title,
                description=desc,
                category="dependency_usage",
                severity=SeverityLevel.INFO,
                evidence_status=match.status,
                file_path=summary_ev.file_path,
                line_start=summary_ev.line_start,
                line_end=summary_ev.line_end,
                evidence=notable_ev,
                metadata={
                    "dependency": match.name,
                    "usage_status": status_label,
                    "is_ambiguous": is_ambig,
                    "total_references": details.get("total_references"),
                    "candidate_modules": details.get("candidate_modules", []),
                },
            )
        )
    return findings


def _resolve_effective_coverage(
    report: IntelligenceReport,
    usage_report: DependencyUsageReport | None,
    coverage: AnalysisCoverage | None,
) -> AnalysisCoverage:
    """Derive coverage from explicit input or fall back safely to report metadata."""
    if coverage is not None:
        return coverage

    py_error_files: list[tuple[str, int | None, str]] = []
    py_parse_errors = 0
    if usage_report is not None:
        py_parse_errors = max(py_parse_errors, usage_report.files_failed)
        for uw in usage_report.warnings:
            if uw.code in {"syntax_error", "invalid_source"} and len(py_error_files) < _MAX_COVERAGE_DIAGNOSTICS:
                py_error_files.append((uw.file_path, normalize_line_number(uw.line_number), uw.code))

    mcp_config_errors = 0
    for match in [*report.llms, *report.agents]:
        for ev in match.evidence:
            raw_py = ev.details.get("python_parse_errors")
            if _is_real_int(raw_py):
                assert raw_py is not None
                py_parse_errors = max(py_parse_errors, raw_py)
            else:
                raw_src = ev.details.get("source_parse_errors")
                if _is_real_int(raw_src) and ev.details.get("framework") != "mcp":
                    assert raw_src is not None
                    py_parse_errors = max(py_parse_errors, raw_src)
            raw_cfg = ev.details.get("config_parse_errors")
            if _is_real_int(raw_cfg):
                assert raw_cfg is not None
                mcp_config_errors = max(mcp_config_errors, raw_cfg)

    return AnalysisCoverage(
        python_parse_errors=py_parse_errors,
        python_parse_error_files=tuple(py_error_files),
        mcp_config_parse_errors=mcp_config_errors,
    )


def _coverage_metadata(cov: AnalysisCoverage) -> dict[str, Any]:
    return {
        "python_files_scanned": cov.python_files_scanned,
        "python_parse_errors": cov.python_parse_errors,
        "python_parse_error_files": [
            {"file_path": fp, "line_number": ln, "code": code}
            for fp, ln, code in cov.python_parse_error_files[:_MAX_COVERAGE_DIAGNOSTICS]
        ],
        "js_ts_files_scanned": cov.js_ts_files_scanned,
        "mcp_config_parse_errors": cov.mcp_config_parse_errors,
        "mcp_config_error_files": list(cov.mcp_config_error_files[:_MAX_COVERAGE_DIAGNOSTICS]),
        "api_spec_parse_errors": cov.api_spec_parse_errors,
        "api_spec_error_files": list(cov.api_spec_error_files[:_MAX_COVERAGE_DIAGNOSTICS]),
        "schema_parse_errors": cov.schema_parse_errors,
        "schema_error_files": list(cov.schema_error_files[:_MAX_COVERAGE_DIAGNOSTICS]),
        "infra_parse_errors": cov.infra_parse_errors,
        "infra_error_files": list(cov.infra_error_files[:_MAX_COVERAGE_DIAGNOSTICS]),
        "test_parse_errors": cov.test_parse_errors,
        "test_error_files": list(cov.test_error_files[:_MAX_COVERAGE_DIAGNOSTICS]),
        "tfvars_files_excluded": cov.tfvars_files_excluded,
        "scanner_errors": cov.scanner_errors,
        "scanner_error_reasons": dict(sorted(cov.scanner_error_reasons.items())),
        "excluded_files_count": cov.excluded_files_count,
        "excluded_file_reasons": dict(sorted(cov.excluded_file_reasons.items())),
        "unsupported_files_count": cov.unsupported_files_count,
        "unsupported_code_languages": list(cov.unsupported_code_languages),
        "ignored_directories_count": cov.ignored_directories_count,
        "usage_analysis_failed": cov.usage_analysis_failed,
        "runtime_verified": False,
    }


def _coverage_diagnostic_evidence(cov: AnalysisCoverage) -> list[EvidenceItem]:
    items: list[EvidenceItem] = []
    for fp, ln, code in cov.python_parse_error_files[:_MAX_COVERAGE_DIAGNOSTICS]:
        line_no = normalize_line_number(ln)
        msg = (
            "Unable to parse Python AST due to syntax error."
            if code == "syntax_error"
            else "Unable to parse Python source input."
        )
        items.append(
            EvidenceItem(
                source=format_evidence_source(fp, line_no),
                file_path=fp,
                line_start=line_no,
                line_end=line_no,
                snippet=None,
                status=EvidenceStatus.UNKNOWN,
                confidence=1.0,
                collector="analysis_coverage",
                details={"error_category": "python_parse_error", "code": code, "message": msg},
            )
        )
    for fp in cov.mcp_config_error_files[:_MAX_COVERAGE_DIAGNOSTICS]:
        if len(items) >= _MAX_COVERAGE_DIAGNOSTICS:
            break
        items.append(
            EvidenceItem(
                source=fp,
                file_path=fp,
                snippet=None,
                status=EvidenceStatus.UNKNOWN,
                confidence=1.0,
                collector="analysis_coverage",
                details={
                    "error_category": "mcp_config_parse_error",
                    "code": "mcp_config_error",
                    "message": "Unable to parse MCP configuration file.",
                },
            )
        )
    for fp in cov.api_spec_error_files[:_MAX_COVERAGE_DIAGNOSTICS]:
        if len(items) >= _MAX_COVERAGE_DIAGNOSTICS:
            break
        items.append(
            EvidenceItem(
                source=fp,
                file_path=fp,
                snippet=None,
                status=EvidenceStatus.UNKNOWN,
                confidence=1.0,
                collector="analysis_coverage",
                details={
                    "error_category": "api_spec_parse_error",
                    "code": "api_spec_error",
                    "message": "Unable to parse API specification file.",
                },
            )
        )
    for fp in cov.schema_error_files[:_MAX_COVERAGE_DIAGNOSTICS]:
        if len(items) >= _MAX_COVERAGE_DIAGNOSTICS:
            break
        items.append(
            EvidenceItem(
                source=fp,
                file_path=fp,
                snippet=None,
                status=EvidenceStatus.UNKNOWN,
                confidence=1.0,
                collector="analysis_coverage",
                details={
                    "error_category": "schema_parse_error",
                    "code": "schema_error",
                    "message": "Unable to parse database schema file.",
                },
            )
        )
    for fp in cov.infra_error_files[:_MAX_COVERAGE_DIAGNOSTICS]:
        if len(items) >= _MAX_COVERAGE_DIAGNOSTICS:
            break
        items.append(
            EvidenceItem(
                source=fp,
                file_path=fp,
                snippet=None,
                status=EvidenceStatus.UNKNOWN,
                confidence=1.0,
                collector="analysis_coverage",
                details={
                    "error_category": "infra_parse_error",
                    "code": "infra_error",
                    "message": "Unable to parse infrastructure configuration file.",
                },
            )
        )
    for fp in cov.test_error_files[:_MAX_COVERAGE_DIAGNOSTICS]:
        if len(items) >= _MAX_COVERAGE_DIAGNOSTICS:
            break
        items.append(
            EvidenceItem(
                source=fp,
                file_path=fp,
                snippet=None,
                status=EvidenceStatus.UNKNOWN,
                confidence=1.0,
                collector="analysis_coverage",
                details={
                    "error_category": "test_parse_error",
                    "code": "test_error",
                    "message": "Unable to parse test file or configuration.",
                },
            )
        )
    for fp, reason in cov.scanner_error_files[:_MAX_COVERAGE_DIAGNOSTICS]:
        if len(items) >= _MAX_COVERAGE_DIAGNOSTICS:
            break
        items.append(
            EvidenceItem(
                source=fp,
                file_path=fp,
                snippet=None,
                status=EvidenceStatus.UNKNOWN,
                confidence=1.0,
                collector="analysis_coverage",
                details={
                    "error_category": "scanner_error",
                    "code": reason,
                    "message": "File could not be read or resolved during repository scanning.",
                },
            )
        )
    if not items:
        items.append(
            EvidenceItem(
                source="analysis_coverage",
                snippet=None,
                status=EvidenceStatus.UNKNOWN,
                confidence=0.0,
                collector="analysis_coverage",
                details=_coverage_metadata(cov),
            )
        )
    return items


def _incomplete_reason_clause(
    cov: AnalysisCoverage,
    *,
    include_mcp_config: bool,
) -> list[str]:
    reasons: list[str] = []
    if cov.python_parse_errors > 0:
        reasons.append(f"{cov.python_parse_errors} Python file(s) failed AST parsing")
    if include_mcp_config and cov.mcp_config_parse_errors > 0:
        reasons.append(
            f"{cov.mcp_config_parse_errors} MCP configuration file(s) could not be parsed"
        )
    if include_mcp_config and cov.api_spec_parse_errors > 0:
        reasons.append(
            f"{cov.api_spec_parse_errors} API specification file(s) could not be parsed"
        )
    if include_mcp_config and cov.schema_parse_errors > 0:
        reasons.append(
            f"{cov.schema_parse_errors} database schema file(s) could not be parsed"
        )
    if include_mcp_config and cov.infra_parse_errors > 0:
        reasons.append(
            f"{cov.infra_parse_errors} infrastructure configuration file(s) could not be parsed"
        )
    if include_mcp_config and cov.test_parse_errors > 0:
        reasons.append(
            f"{cov.test_parse_errors} test file(s) or configuration(s) could not be parsed"
        )
    if cov.scanner_errors > 0:
        reasons.append(f"{cov.scanner_errors} file/directory error(s) occurred during scanning")
    if cov.usage_analysis_failed:
        reasons.append("dependency usage analysis encountered an internal failure")
    if cov.unsupported_code_languages:
        langs = ", ".join(cov.unsupported_code_languages)
        reasons.append(f"source code includes unsupported language(s) for static discovery: {langs}")
    return reasons


def build_intelligence_findings(
    report: IntelligenceReport,
    *,
    usage_report: DependencyUsageReport | None = None,
    coverage: AnalysisCoverage | None = None,
    architecture_relationships: ArchitectureGraph | None = None,
    module_graph: TypedArchitectureGraph | None = None,
    mermaid_diagrams: dict[str, str] | None = None,
    cache_stats: CacheStatistics | None = None,
) -> list[Finding]:
    """Emit transparent summary findings honoring incomplete static-analysis coverage."""
    cov = _resolve_effective_coverage(report, usage_report, coverage)
    cov_meta = _coverage_metadata(cov)
    findings: list[Finding] = []

    llm_reasons = _incomplete_reason_clause(cov, include_mcp_config=False)
    agent_reasons = _incomplete_reason_clause(cov, include_mcp_config=True)
    has_hard_incomplete = (
        cov.python_parse_errors > 0
        or cov.mcp_config_parse_errors > 0
        or cov.api_spec_parse_errors > 0
        or cov.schema_parse_errors > 0
        or cov.infra_parse_errors > 0
        or cov.test_parse_errors > 0
        or cov.scanner_errors > 0
        or cov.usage_analysis_failed
    )
    has_testing = any(
        m.category in {"testing_framework", "test_structure"} for m in report.frameworks
    )

    if not report.llms:
        if llm_reasons:
            findings.append(
                Finding(
                    id=f"{report.project_id}:intel:no_llm",
                    title="LLM integration status unknown (incomplete analysis)",
                    description=(
                        "Static inspection could not confirm absence of LLM integrations because: "
                        + "; ".join(llm_reasons)
                        + ". Runtime execution is not verified."
                    ),
                    category="intelligence_discovery",
                    severity=SeverityLevel.INFO,
                    evidence_status=EvidenceStatus.UNKNOWN,
                    evidence=_coverage_diagnostic_evidence(cov),
                    metadata=cov_meta,
                )
            )
        else:
            findings.append(
                Finding(
                    id=f"{report.project_id}:intel:no_llm",
                    title="No LLM integration detected",
                    description="Static inspection found neither active LLM API invocations nor LLM SDK dependencies.",
                    category="intelligence_discovery",
                    severity=SeverityLevel.INFO,
                    evidence_status=EvidenceStatus.NOT_DETECTED,
                    metadata=cov_meta,
                )
            )

    if not report.agents:
        if agent_reasons:
            findings.append(
                Finding(
                    id=f"{report.project_id}:intel:no_agent",
                    title="AI agent / MCP integration status unknown (incomplete analysis)",
                    description=(
                        "Static inspection could not confirm absence of AI agent or MCP integrations because: "
                        + "; ".join(agent_reasons)
                        + ". Runtime execution is not verified."
                    ),
                    category="intelligence_discovery",
                    severity=SeverityLevel.INFO,
                    evidence_status=EvidenceStatus.UNKNOWN,
                    evidence=_coverage_diagnostic_evidence(cov),
                    metadata=cov_meta,
                )
            )
        else:
            findings.append(
                Finding(
                    id=f"{report.project_id}:intel:no_agent",
                    title="No AI agent orchestration detected",
                    description=(
                        "No LangGraph, LangChain, CrewAI, AutoGen, MCP, or CodeLens BaseAgent "
                        "orchestration constructs were found."
                    ),
                    category="intelligence_discovery",
                    severity=SeverityLevel.INFO,
                    evidence_status=EvidenceStatus.NOT_DETECTED,
                    metadata=cov_meta,
                )
            )

    if not has_testing:
        test_reasons: list[str] = []
        if cov.python_parse_errors > 0:
            test_reasons.append(f"{cov.python_parse_errors} Python file(s) failed AST parsing")
        if cov.test_parse_errors > 0:
            test_reasons.append(
                f"{cov.test_parse_errors} test file(s) or configuration(s) could not be parsed"
            )
        if cov.scanner_errors > 0:
            test_reasons.append(
                f"{cov.scanner_errors} file/directory error(s) occurred during scanning"
            )
        if cov.unsupported_code_languages:
            langs = ", ".join(cov.unsupported_code_languages)
            test_reasons.append(
                f"source code includes unsupported language(s) for static discovery: {langs}"
            )
        if test_reasons:
            findings.append(
                Finding(
                    id=f"{report.project_id}:intel:no_tests",
                    title="Testing framework status unknown (incomplete analysis)",
                    description=(
                        "Static inspection could not confirm absence of testing frameworks because: "
                        + "; ".join(test_reasons)
                        + ". Runtime execution is not verified."
                    ),
                    category="testing_discovery",
                    severity=SeverityLevel.INFO,
                    evidence_status=EvidenceStatus.UNKNOWN,
                    evidence=_coverage_diagnostic_evidence(cov),
                    metadata=cov_meta,
                )
            )
        else:
            findings.append(
                Finding(
                    id=f"{report.project_id}:intel:no_tests",
                    title="No testing framework detected",
                    description=(
                        "Static inspection found no recognized test frameworks, test configs, "
                        "or test files. Runtime execution is not verified."
                    ),
                    category="testing_discovery",
                    severity=SeverityLevel.INFO,
                    evidence_status=EvidenceStatus.NOT_DETECTED,
                    metadata=cov_meta,
                )
            )

    if has_hard_incomplete and (
        report.llms
        or report.agents
        or cov.infra_parse_errors > 0
        or cov.test_parse_errors > 0
    ):
        # Preserve confirmed/configuration matches while surfacing incomplete source coverage.
        cov_reasons = _incomplete_reason_clause(cov, include_mcp_config=True)
        findings.append(
            Finding(
                id=f"{report.project_id}:intel:analysis_coverage",
                title="Incomplete static analysis coverage",
                description=(
                    "Existing detections are preserved, but static coverage was incomplete: "
                    + "; ".join(cov_reasons)
                    + ". Runtime execution is not verified."
                ),
                category="analysis_coverage",
                severity=SeverityLevel.INFO,
                evidence_status=EvidenceStatus.UNKNOWN,
                evidence=_coverage_diagnostic_evidence(cov),
                metadata=cov_meta,
            )
        )

    def _emit_matches(items: list[TechnologyMatch], category: str) -> None:
        for idx, item in enumerate(items[:10]):
            first_ev = item.evidence[0] if item.evidence else None
            findings.append(
                Finding(
                    id=f"{report.project_id}:intel:{category}:{idx}",
                    title=f"Detected {item.name} ({category})",
                    description=item.notes or f"Confirmed {item.name} in project workspace.",
                    category=category,
                    severity=SeverityLevel.INFO,
                    evidence_status=item.status,
                    file_path=first_ev.file_path if first_ev else None,
                    line_start=first_ev.line_start if first_ev else None,
                    line_end=first_ev.line_end if first_ev else None,
                    evidence=item.evidence,
                )
            )

    def _emit_grouped(items: list[TechnologyMatch], default_category: str) -> None:
        by_cat: dict[str, list[TechnologyMatch]] = {}
        for item in items:
            cat = item.category or default_category
            by_cat.setdefault(cat, []).append(item)
        for cat, cat_items in by_cat.items():
            for idx, item in enumerate(cat_items[:15]):
                first_ev = item.evidence[0] if item.evidence else None
                findings.append(
                    Finding(
                        id=f"{report.project_id}:intel:{cat}:{idx}",
                        title=f"Detected {item.name} ({cat})",
                        description=item.notes or f"Confirmed {item.name} in project workspace.",
                        category=cat,
                        severity=SeverityLevel.INFO,
                        evidence_status=item.status,
                        file_path=first_ev.file_path if first_ev else None,
                        line_start=first_ev.line_start if first_ev else None,
                        line_end=first_ev.line_end if first_ev else None,
                        evidence=item.evidence,
                    )
                )

    _emit_grouped(report.frameworks, "framework")
    _emit_grouped(report.databases, "database")
    _emit_matches(report.llms, "llm")
    _emit_matches(report.agents, "agent")
    _emit_matches(report.rag_components, "rag")
    _emit_grouped(report.infrastructure, "infrastructure")
    if architecture_relationships is not None and (
        architecture_relationships.nodes or architecture_relationships.edges
    ):
        arch_meta = architecture_relationships.to_metadata()
        direct_edges = sum(1 for e in architecture_relationships.edges if e.verification == "direct")
        arch_status = (
            EvidenceStatus.SOURCE_CONFIRMED
            if direct_edges > 0
            else (EvidenceStatus.INFERRED if architecture_relationships.edges else EvidenceStatus.UNKNOWN)
        )
        findings.append(
            Finding(
                id=f"{report.project_id}:intel:architecture_relationships",
                title="Application architecture relationships",
                description=(
                    f"Mapped {len(architecture_relationships.nodes)} component node(s), "
                    f"{len(architecture_relationships.edges)} relationship edge(s) "
                    f"({direct_edges} direct, {architecture_relationships.unresolved_count} unresolved dynamic), "
                    f"and {len(architecture_relationships.flows)} traced flow(s). "
                    "Static evidence only; runtime execution is not verified."
                ),
                category="architecture_relationship",
                severity=SeverityLevel.INFO,
                evidence_status=arch_status,
                evidence=[
                    EvidenceItem(
                        source="architecture_relationships",
                        snippet=None,
                        status=arch_status,
                        confidence=0.9 if direct_edges > 0 else 0.7,
                        collector="architecture_relationships",
                        details=arch_meta,
                    )
                ],
                metadata=arch_meta,
            )
        )
    if module_graph is not None:
        mg_meta = module_graph.to_metadata()
        if mermaid_diagrams:
            mg_meta["mermaid_diagrams"] = dict(sorted(mermaid_diagrams.items()))
        direct_mg = sum(1 for e in module_graph.edges if e.provenance.value == "direct")
        inferred_mg = sum(1 for e in module_graph.edges if e.provenance.value == "inferred")
        if direct_mg > 0:
            mg_status = EvidenceStatus.SOURCE_CONFIRMED
        elif inferred_mg > 0:
            mg_status = EvidenceStatus.INFERRED
        elif module_graph.incomplete_analysis or module_graph.unresolved_imports:
            mg_status = EvidenceStatus.UNKNOWN
        else:
            mg_status = EvidenceStatus.NOT_DETECTED if not module_graph.nodes else EvidenceStatus.SOURCE_CONFIRMED
        findings.append(
            Finding(
                id=f"{report.project_id}:intel:module_architecture_graph",
                title="Module dependency & typed architecture graph",
                description=(
                    f"Built typed graph with {len(module_graph.nodes)} node(s), "
                    f"{len(module_graph.edges)} edge(s) ({direct_mg} direct, "
                    f"{inferred_mg} inferred, {len(module_graph.unresolved_imports)} unresolved import(s)), "
                    f"{len(module_graph.cycles)} cycle(s), and "
                    f"{len(module_graph.layer_violations)} potential layer violation(s). "
                    "Static analysis only; runtime execution is not verified."
                ),
                category="architecture_graph",
                severity=SeverityLevel.INFO,
                evidence_status=mg_status,
                evidence=[
                    EvidenceItem(
                        source="module_architecture_graph",
                        snippet=None,
                        status=mg_status,
                        confidence=0.92 if direct_mg > 0 else (0.7 if inferred_mg > 0 else 0.0),
                        collector="module_graph_builder",
                        details=mg_meta,
                    )
                ],
                metadata=mg_meta,
            )
        )
        if module_graph.cycles:
            cycle_dicts = [c.to_dict() for c in module_graph.cycles]
            runtime_cycles = sum(1 for c in module_graph.cycles if not c.type_checking_only)
            cyc_status = (
                EvidenceStatus.SOURCE_CONFIRMED if runtime_cycles > 0 else EvidenceStatus.INFERRED
            )
            findings.append(
                Finding(
                    id=f"{report.project_id}:intel:circular_dependencies",
                    title=f"Circular dependencies detected ({len(module_graph.cycles)})",
                    description=(
                        f"Detected {len(module_graph.cycles)} circular dependency cycle(s) "
                        f"({runtime_cycles} non-TYPE_CHECKING). Static import graph evidence only; "
                        "runtime import failure is not verified."
                    ),
                    category="architecture_cycle",
                    severity=SeverityLevel.LOW if runtime_cycles > 0 else SeverityLevel.INFO,
                    evidence_status=cyc_status,
                    evidence=[
                        EvidenceItem(
                            source="module_architecture_graph",
                            snippet=None,
                            status=cyc_status,
                            confidence=0.9 if runtime_cycles > 0 else 0.7,
                            collector="module_graph_builder",
                            details={"cycles": cycle_dicts, "runtime_verified": False},
                        )
                    ],
                    metadata={
                        "cycle_count": len(module_graph.cycles),
                        "runtime_cycle_count": runtime_cycles,
                        "cycles": cycle_dicts,
                        "cycles_truncated": module_graph.cycles_truncated,
                        "runtime_verified": False,
                    },
                )
            )
        if module_graph.layer_violations:
            lv_dicts = [lv.to_dict() for lv in module_graph.layer_violations]
            findings.append(
                Finding(
                    id=f"{report.project_id}:intel:layer_violations",
                    title=f"Potential layer boundary violations ({len(module_graph.layer_violations)})",
                    description=(
                        f"Observed {len(module_graph.layer_violations)} potential architectural "
                        "layer violation(s) from static dependencies. Review before treating as defects."
                    ),
                    category="architecture_layer_violation",
                    severity=SeverityLevel.INFO,
                    evidence_status=EvidenceStatus.INFERRED,
                    evidence=[
                        EvidenceItem(
                            source="module_architecture_graph",
                            snippet=None,
                            status=EvidenceStatus.INFERRED,
                            confidence=0.75,
                            collector="module_graph_builder",
                            details={"violations": lv_dicts, "runtime_verified": False},
                        )
                    ],
                    metadata={
                        "violation_count": len(module_graph.layer_violations),
                        "violations": lv_dicts,
                        "violations_truncated": module_graph.violations_truncated,
                        "runtime_verified": False,
                    },
                )
            )
        for pat in module_graph.patterns:
            findings.append(
                Finding(
                    id=f"{report.project_id}:intel:architecture_pattern:{pat.pattern_id}",
                    title=f"Architecture pattern: {pat.name}",
                    description=pat.evidence_summary,
                    category="architecture_pattern",
                    severity=SeverityLevel.INFO,
                    evidence_status=pat.verification_status,
                    evidence=[
                        EvidenceItem(
                            source="module_architecture_graph",
                            snippet=None,
                            status=pat.verification_status,
                            confidence=pat.confidence,
                            collector="module_graph_builder",
                            details=pat.to_dict(),
                        )
                    ],
                    metadata={**pat.to_dict(), "runtime_verified": False},
                )
            )
    findings.extend(_build_dependency_usage_findings(report, usage_report))
    if cache_stats is not None:
        c_meta = cache_stats.to_metadata()
        degraded = (
            cache_stats.cache_status in {"corrupted", "schema_mismatch", "fallback_full", "locked"}
            or cache_stats.unstable_files > 0
            or cache_stats.failed_files > 0
        )
        c_status = (
            EvidenceStatus.UNKNOWN
            if degraded
            else EvidenceStatus.CONFIGURATION_CONFIRMED
        )
        findings.append(
            Finding(
                id=f"{report.project_id}:intel:incremental_cache",
                title=f"Incremental analysis cache ({cache_stats.cache_status})",
                description=(
                    f"Considered {cache_stats.files_considered} file(s): "
                    f"{cache_stats.cache_hits} hit(s), {cache_stats.cache_misses} miss(es), "
                    f"{cache_stats.changed_files} changed, {cache_stats.added_files} added, "
                    f"{cache_stats.removed_files} removed, {cache_stats.renamed_files} renamed, "
                    f"{cache_stats.invalidated_entries} invalidated. "
                    "Cache hits reuse static file-local facts only and do not imply runtime verification."
                ),
                category="analysis_cache",
                severity=SeverityLevel.INFO,
                evidence_status=c_status,
                evidence=[
                    EvidenceItem(
                        source="incremental_fact_cache",
                        snippet=None,
                        status=c_status,
                        confidence=1.0 if not degraded else 0.5,
                        collector="incremental_cache",
                        details=c_meta,
                    )
                ],
                metadata=c_meta,
            )
        )
    return findings
