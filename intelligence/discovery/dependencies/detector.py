"""Dependency discovery facade and usage-evidence merge helpers."""

from __future__ import annotations

from intelligence.discovery.dependencies.usage_analyzer import (
    DependencyUsageRecord,
    DependencyUsageReport,
    SourceImport,
    UsageStatus,
)
from intelligence.repository.scanner import ScannedFile
from intelligence.scanners.manifest_parser import parse_declared_dependencies, to_dependency_matches
from shared.enums import EvidenceStatus
from shared.schemas import EvidenceItem, TechnologyMatch

MAX_IMPORT_EVIDENCE_PER_MATCH = 20

_USAGE_TO_EVIDENCE_STATUS: dict[UsageStatus, EvidenceStatus] = {
    UsageStatus.REFERENCED: EvidenceStatus.SOURCE_CONFIRMED,
    UsageStatus.IMPORTED: EvidenceStatus.SOURCE_CONFIRMED,
    UsageStatus.IMPORTED_NOT_REFERENCED: EvidenceStatus.SOURCE_CONFIRMED,
    UsageStatus.DECLARED: EvidenceStatus.CONFIGURATION_CONFIRMED,
    UsageStatus.NOT_OBSERVED: EvidenceStatus.CONFIGURATION_CONFIRMED,
    UsageStatus.UNKNOWN: EvidenceStatus.UNKNOWN,
}

# Higher value wins when multiple declarations in the same manifest share a key.
_USAGE_STATUS_PRECEDENCE: dict[UsageStatus, int] = {
    UsageStatus.REFERENCED: 5,
    UsageStatus.IMPORTED: 4,
    UsageStatus.IMPORTED_NOT_REFERENCED: 3,
    UsageStatus.NOT_OBSERVED: 2,
    UsageStatus.DECLARED: 1,
    UsageStatus.UNKNOWN: 0,
}


def detect_dependencies(files: list[ScannedFile]) -> list[TechnologyMatch]:
    deps = parse_declared_dependencies(files)
    return to_dependency_matches(deps)


def _format_source_ref(file_path: str, line_number: int | None) -> str:
    return f"{file_path}:{line_number}" if line_number is not None else file_path


def _match_key(match: TechnologyMatch) -> tuple[str, str, str] | None:
    for ev in match.evidence:
        eco = ev.details.get("ecosystem")
        norm = ev.details.get("normalized_name")
        manifest = ev.file_path
        if isinstance(eco, str) and isinstance(norm, str) and isinstance(manifest, str):
            return (eco, norm, manifest)
    return None


def _import_dedup_key(
    imp: SourceImport,
) -> tuple[str, int, str, str, str | None, str | None, str | None, int]:
    return (
        imp.file_path,
        imp.line_number,
        imp.statement_type,
        imp.imported_module,
        imp.imported_symbol,
        imp.bound_name,
        imp.alias,
        imp.level,
    )


def _build_merged_notes(
    *,
    primary_usage: UsageStatus,
    final_status: EvidenceStatus,
    recs: list[DependencyUsageRecord],
    total_imports: int,
    importing_file_count: int,
    total_references: int | None,
    has_indeterminate_refs: bool,
    has_unresolved_declaration: bool,
    evidence_truncated: bool,
) -> str:
    if primary_usage == UsageStatus.REFERENCED:
        refs_label = (
            f"{total_references} observed reference(s)"
            if total_references is not None
            else "observed references"
        )
        text = (
            f"Matched {total_imports} static import(s) across {importing_file_count} file(s) "
            f"with {refs_label}. Static evidence only; runtime execution is not verified."
        )
        if has_indeterminate_refs:
            text += " Some matched import bindings had indeterminate reference counts."
    elif primary_usage == UsageStatus.IMPORTED:
        text = (
            f"Matched {total_imports} static import(s) across {importing_file_count} file(s); "
            "reference count is indeterminate (e.g., wildcard or bare root import). "
            "Static evidence only; runtime execution is not verified."
        )
    elif primary_usage == UsageStatus.IMPORTED_NOT_REFERENCED:
        text = (
            f"Matched {total_imports} static import(s) across {importing_file_count} file(s), "
            "but no further reference was observed for the bound name(s). "
            "This does not prove the dependency is unused (it may be imported for side effects, "
            "re-exported, or accessed dynamically)."
        )
    elif primary_usage == UsageStatus.NOT_OBSERVED:
        text = (
            "Declared in manifest; no matching static import was observed in analyzed source files. "
            "This does not prove the dependency is unused (it may be loaded dynamically, via plugins, "
            "reflection, entry points, CLI tools, templates, or transitively)."
        )
    elif primary_usage == UsageStatus.DECLARED:
        if final_status == EvidenceStatus.UNKNOWN:
            text = (
                "Dynamic or unresolved dependency declaration in an ecosystem not yet analyzed "
                "for static source imports."
            )
        else:
            eco = recs[0].ecosystem
            text = (
                f"Declared in manifest; static import analysis is not yet implemented "
                f"for ecosystem '{eco}'."
            )
    else:
        base_note = recs[0].notes.strip()
        text = base_note or (
            "Dependency usage could not be determined reliably from static analysis."
        )

    if has_unresolved_declaration and primary_usage in {
        UsageStatus.REFERENCED,
        UsageStatus.IMPORTED,
        UsageStatus.IMPORTED_NOT_REFERENCED,
    }:
        text += " Coexists with dynamic or unresolved declaration(s) in the same manifest."
    if evidence_truncated:
        text += (
            f" Import evidence capped at {MAX_IMPORT_EVIDENCE_PER_MATCH} of "
            f"{total_imports} matched import(s); aggregate counts reflect all matches."
        )
    return text


def merge_dependency_usage(
    base_matches: list[TechnologyMatch],
    usage_report: DependencyUsageReport,
) -> list[TechnologyMatch]:
    """Merge static dependency usage evidence into manifest ``TechnologyMatch`` objects.

    Pure function: never mutates ``base_matches`` or ``usage_report``. Preserves
    every existing manifest ``EvidenceItem``, appends up to
    ``MAX_IMPORT_EVIDENCE_PER_MATCH`` source-import evidence items (always with
    ``snippet=None``), and appends one compact ``dependency_usage_summary`` item
    carrying un-truncated aggregate counts and ambiguity flags.
    """
    records_by_key: dict[tuple[str, str, str], list[DependencyUsageRecord]] = {}
    for rec in usage_report.dependencies:
        key = (rec.ecosystem, rec.normalized_name, rec.manifest_file)
        records_by_key.setdefault(key, []).append(rec)

    merged: list[TechnologyMatch] = []
    for base in base_matches:
        preserved_evidence = [ev.model_copy(deep=True) for ev in base.evidence]
        match_key = _match_key(base)
        recs = records_by_key.get(match_key, []) if match_key is not None else []
        if not recs:
            merged.append(base.model_copy(update={"evidence": preserved_evidence}))
            continue

        primary_usage = max(
            (rec.status for rec in recs),
            key=lambda status: _USAGE_STATUS_PRECEDENCE[status],
        )
        mapped_status = _USAGE_TO_EVIDENCE_STATUS[primary_usage]
        # Never downgrade dynamic/unresolved manifest matches when an ecosystem is unanalyzed.
        if base.status == EvidenceStatus.UNKNOWN and primary_usage == UsageStatus.DECLARED:
            final_status = EvidenceStatus.UNKNOWN
        else:
            final_status = mapped_status

        has_unresolved_declaration = any(
            ev.status == EvidenceStatus.UNKNOWN
            or bool(ev.details.get("is_dynamic"))
            or ev.details.get("group") == "unresolved"
            for ev in preserved_evidence
        )
        is_ambiguous = any(rec.is_ambiguous for rec in recs) or has_unresolved_declaration

        # Deduplicate matched imports across duplicate manifest entries in the same file.
        unique_imports_map: dict[
            tuple[str, int, str, str, str | None, str | None, str | None, int], SourceImport
        ] = {}
        confirmed_import_keys: set[
            tuple[str, int, str, str, str | None, str | None, str | None, int]
        ] = set()
        for rec in recs:
            rec_confirms = (
                rec.status
                in {
                    UsageStatus.REFERENCED,
                    UsageStatus.IMPORTED,
                    UsageStatus.IMPORTED_NOT_REFERENCED,
                }
                and not rec.is_ambiguous
            )
            for imp in rec.matched_imports:
                imp_key = _import_dedup_key(imp)
                unique_imports_map.setdefault(imp_key, imp)
                if rec_confirms:
                    confirmed_import_keys.add(imp_key)

        unique_imports = sorted(
            unique_imports_map.values(),
            key=lambda imp: (
                imp.file_path,
                imp.line_number,
                imp.imported_module,
                imp.imported_symbol or "",
                imp.alias or "",
            ),
        )
        importing_files = sorted({imp.file_path for imp in unique_imports})
        known_ref_counts = [
            imp.reference_count for imp in unique_imports if imp.reference_count is not None
        ]
        total_references: int | None = sum(known_ref_counts) if known_ref_counts else None
        has_indeterminate_refs = any(imp.reference_count is None for imp in unique_imports)
        evidence_truncated = len(unique_imports) > MAX_IMPORT_EVIDENCE_PER_MATCH

        candidate_modules = sorted({mod for rec in recs for mod in rec.candidate_modules})
        detection_methods = sorted({rec.detection_method for rec in recs})
        ecosystem_analyzed = any(
            rec.detection_method != "not_analyzed_ecosystem" for rec in recs
        )
        usage_confidence = max(
            (rec.confidence for rec in recs if rec.status == primary_usage),
            default=0.0,
        )

        import_evidence: list[EvidenceItem] = []
        for imp in unique_imports[:MAX_IMPORT_EVIDENCE_PER_MATCH]:
            imp_key = _import_dedup_key(imp)
            imp_status = (
                EvidenceStatus.SOURCE_CONFIRMED
                if imp_key in confirmed_import_keys
                else EvidenceStatus.UNKNOWN
            )
            line_no = imp.line_number if imp.line_number >= 1 else None
            import_evidence.append(
                EvidenceItem(
                    source=_format_source_ref(imp.file_path, line_no),
                    file_path=imp.file_path,
                    line_start=line_no,
                    line_end=line_no,
                    snippet=None,
                    status=imp_status,
                    confidence=imp.confidence,
                    collector="dependency_usage_analyzer",
                    details={
                        "evidence_kind": "source_import",
                        "usage_status": primary_usage.value,
                        "statement_type": imp.statement_type,
                        "imported_module": imp.imported_module,
                        "top_level_module": imp.top_level_module,
                        "imported_symbol": imp.imported_symbol,
                        "bound_name": imp.bound_name,
                        "alias": imp.alias,
                        "reference_count": imp.reference_count,
                        "origin": imp.origin.value,
                        "level": imp.level,
                        "detection_method": imp.detection_method,
                        "is_ambiguous": is_ambiguous,
                    },
                )
            )

        first_manifest_ev = preserved_evidence[0] if preserved_evidence else None
        manifest_file = first_manifest_ev.file_path if first_manifest_ev else recs[0].manifest_file
        manifest_line = first_manifest_ev.line_start if first_manifest_ev else recs[0].manifest_line
        summary_ev = EvidenceItem(
            source=_format_source_ref(manifest_file or recs[0].manifest_file, manifest_line),
            file_path=manifest_file,
            line_start=manifest_line,
            line_end=manifest_line,
            snippet=None,
            status=final_status,
            confidence=usage_confidence,
            collector="dependency_usage_summary",
            details={
                "evidence_kind": "usage_summary",
                "ecosystem": recs[0].ecosystem,
                "normalized_name": recs[0].normalized_name,
                "usage_status": primary_usage.value,
                "candidate_modules": candidate_modules,
                "total_references": total_references,
                "total_matched_imports": len(unique_imports),
                "importing_files": importing_files,
                "importing_file_count": len(importing_files),
                "has_indeterminate_references": has_indeterminate_refs,
                "evidence_truncated": evidence_truncated,
                "import_evidence_limit": MAX_IMPORT_EVIDENCE_PER_MATCH,
                "is_ambiguous": is_ambiguous,
                "has_unresolved_declaration": has_unresolved_declaration,
                "ecosystem_analyzed": ecosystem_analyzed,
                "detection_methods": detection_methods,
                "declaration_count": len(recs),
            },
        )

        notes = _build_merged_notes(
            primary_usage=primary_usage,
            final_status=final_status,
            recs=recs,
            total_imports=len(unique_imports),
            importing_file_count=len(importing_files),
            total_references=total_references,
            has_indeterminate_refs=has_indeterminate_refs,
            has_unresolved_declaration=has_unresolved_declaration,
            evidence_truncated=evidence_truncated,
        )
        merged.append(
            TechnologyMatch(
                name=base.name,
                category=base.category,
                version=base.version,
                status=final_status,
                evidence=preserved_evidence + import_evidence + [summary_ev],
                notes=notes,
            )
        )
    return merged
