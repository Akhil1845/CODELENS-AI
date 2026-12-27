"""Evidence-backed intelligence report builder."""

from __future__ import annotations

from collections import Counter
from typing import Any

from intelligence.discovery.dependencies.usage_analyzer import DependencyUsageReport
from shared.enums import EvidenceStatus, SeverityLevel
from shared.schemas import EvidenceItem, Finding, IntelligenceReport, TechnologyMatch

_MAX_NOTABLE_DEPENDENCY_FINDINGS = 5
_MAX_UNDECLARED_PREVIEW = 20
_MAX_INTERNAL_MODULES_PREVIEW = 30
_MAX_SUMMARY_EVIDENCE_ITEMS = 10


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


def build_intelligence_findings(
    report: IntelligenceReport,
    *,
    usage_report: DependencyUsageReport | None = None,
) -> list[Finding]:
    """Emit transparent summary findings noting confirmed components and absence of unverified ones."""
    findings: list[Finding] = []
    if not report.llms:
        findings.append(
            Finding(
                id=f"{report.project_id}:intel:no_llm",
                title="No LLM integration detected",
                description="Static inspection found neither active LLM API invocations nor LLM SDK dependencies.",
                category="intelligence_discovery",
                severity=SeverityLevel.INFO,
                evidence_status=EvidenceStatus.NOT_DETECTED,
            )
        )
    if not report.agents:
        findings.append(
            Finding(
                id=f"{report.project_id}:intel:no_agent",
                title="No AI agent orchestration detected",
                description="No LangGraph/LangChain/CrewAI/BaseAgent orchestration constructs were found.",
                category="intelligence_discovery",
                severity=SeverityLevel.INFO,
                evidence_status=EvidenceStatus.NOT_DETECTED,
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

    _emit_matches(report.frameworks, "framework")
    _emit_matches(report.databases, "database")
    _emit_matches(report.llms, "llm")
    _emit_matches(report.agents, "agent")
    _emit_matches(report.rag_components, "rag")
    findings.extend(_build_dependency_usage_findings(report, usage_report))
    return findings
