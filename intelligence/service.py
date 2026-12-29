"""Central Project Intelligence service implementing IntelligenceServiceProtocol."""

from __future__ import annotations

from collections import Counter
from functools import lru_cache
from pathlib import Path

from intelligence.architecture.analyzer import summarize_architecture
from intelligence.discovery.agents.detector import (
    AgentDetectionDiagnostics,
    detect_agents_with_diagnostics,
)
from intelligence.discovery.apis.detector import detect_apis
from intelligence.discovery.databases.detector import detect_databases
from intelligence.discovery.dependencies.detector import merge_dependency_usage
from intelligence.discovery.dependencies.usage_analyzer import (
    DependencyUsageReport,
    analyze_dependency_usage,
)
from intelligence.discovery.frameworks.detector import detect_frameworks
from intelligence.discovery.infrastructure.detector import detect_infrastructure
from intelligence.discovery.languages.detector import detect_languages
from intelligence.discovery.llms.detector import detect_llms
from intelligence.discovery.rag.detector import detect_rag_components
from intelligence.reports.builder import AnalysisCoverage, build_intelligence_findings
from intelligence.repository.scanner import RepositoryScanResult, scan_repository
from intelligence.scanners.manifest_parser import parse_manifests, to_dependency_matches
from shared.schemas import IntelligenceReport
from shared.utilities import validate_project_id

_MAX_MANIFEST_WARNINGS = 20
_MAX_USAGE_WARNINGS = 20
_MAX_SCAN_WARNINGS = 20
_MAX_COVERAGE_DIAGNOSTICS = 20
_USAGE_FAILURE_WARNING = (
    "Dependency usage analysis failed; retaining manifest-only dependency results."
)
_SUPPORTED_AGENT_LLM_LANGUAGES: frozenset[str] = frozenset(
    {"python", "javascript", "typescript"}
)
_NON_PROGRAMMING_CODE_LANGUAGES: frozenset[str] = frozenset(
    {"html", "css", "scss", "sass", "sql"}
)


def _format_warning_location(file_path: str, line_number: int | None) -> str:
    return f"{file_path}:{line_number}" if line_number is not None else file_path


def _build_analysis_coverage(
    scan_result: RepositoryScanResult,
    agent_diag: AgentDetectionDiagnostics,
    usage_report: DependencyUsageReport | None,
    *,
    usage_failed: bool,
) -> AnalysisCoverage:
    scanner_error_reasons: Counter[str] = Counter()
    scanner_error_files: list[tuple[str, str]] = []
    excluded_reasons: Counter[str] = Counter()
    excluded_count = 0
    unsupported_count = 0
    skipped_error_count = 0

    for rec in scan_result.skipped_files:
        if rec.reason == "unsupported_file":
            unsupported_count += 1
        elif rec.status == "error":
            skipped_error_count += 1
            scanner_error_reasons[rec.reason] += 1
            if len(scanner_error_files) < _MAX_COVERAGE_DIAGNOSTICS:
                scanner_error_files.append((rec.relative_path, rec.reason))
        else:
            excluded_count += 1
            excluded_reasons[rec.reason] += 1

    extra_scan_errors = max(0, len(scan_result.errors) - skipped_error_count)
    if extra_scan_errors > 0:
        scanner_error_reasons["traversal_or_root_error"] += extra_scan_errors
    total_scanner_errors = skipped_error_count + extra_scan_errors

    unsupported_code_langs = sorted(
        {
            f.language
            for f in scan_result.files
            if f.category == "code"
            and f.language not in _SUPPORTED_AGENT_LLM_LANGUAGES
            and f.language not in _NON_PROGRAMMING_CODE_LANGUAGES
        }
    )

    py_error_files: list[tuple[str, int | None, str]] = []
    py_parse_errors = agent_diag.python_parse_errors
    if usage_report is not None:
        py_parse_errors = max(py_parse_errors, usage_report.files_failed)
        for uw in usage_report.warnings:
            if (
                uw.code in {"syntax_error", "invalid_source"}
                and len(py_error_files) < _MAX_COVERAGE_DIAGNOSTICS
            ):
                py_error_files.append((uw.file_path, uw.line_number, uw.code))
    if not py_error_files and agent_diag.python_parse_error_files:
        for fp in agent_diag.python_parse_error_files[:_MAX_COVERAGE_DIAGNOSTICS]:
            py_error_files.append((fp, None, "syntax_error"))

    return AnalysisCoverage(
        python_files_scanned=agent_diag.python_files_scanned,
        python_parse_errors=py_parse_errors,
        python_parse_error_files=tuple(py_error_files),
        js_ts_files_scanned=agent_diag.js_ts_files_scanned,
        mcp_config_parse_errors=agent_diag.mcp_config_parse_errors,
        mcp_config_error_files=agent_diag.mcp_config_error_files,
        scanner_errors=total_scanner_errors,
        scanner_error_reasons=dict(sorted(scanner_error_reasons.items())),
        scanner_error_files=tuple(scanner_error_files),
        excluded_files_count=excluded_count,
        excluded_file_reasons=dict(sorted(excluded_reasons.items())),
        unsupported_files_count=unsupported_count,
        unsupported_code_languages=tuple(unsupported_code_langs),
        ignored_directories_count=len(scan_result.ignored_directories),
        usage_analysis_failed=usage_failed,
    )


class IntelligenceService:
    """Runs static project discovery with zero untrusted code execution."""

    def analyze_project(self, project_id: str, project_path: Path | str) -> IntelligenceReport:
        pid = validate_project_id(project_id)
        root = Path(project_path).resolve()
        scan_result = scan_repository(root)
        files = scan_result.files
        manifest_result = parse_manifests(files)
        deps = manifest_result.dependencies

        warnings: list[str] = [] if files else [f"No indexable files discovered under '{root}'."]
        for scan_err in scan_result.errors[:_MAX_SCAN_WARNINGS]:
            warnings.append(f"[scan_error] {scan_err}")
        if len(scan_result.errors) > _MAX_SCAN_WARNINGS:
            omitted = len(scan_result.errors) - _MAX_SCAN_WARNINGS
            warnings.append(f"Additional scan errors omitted ({omitted} more).")
        for mw in manifest_result.warnings[:_MAX_MANIFEST_WARNINGS]:
            loc = _format_warning_location(mw.manifest_file, mw.line_number)
            warnings.append(f"[{mw.code}] {loc}: {mw.message}")
        if len(manifest_result.warnings) > _MAX_MANIFEST_WARNINGS:
            omitted = len(manifest_result.warnings) - _MAX_MANIFEST_WARNINGS
            warnings.append(f"Additional manifest warnings omitted ({omitted} more).")

        languages = detect_languages(files)
        frameworks = detect_frameworks(files, deps)
        base_dependencies = to_dependency_matches(deps)
        usage_report: DependencyUsageReport | None = None
        usage_failed = False
        try:
            usage_report = analyze_dependency_usage(files, deps)
            dependencies = merge_dependency_usage(base_dependencies, usage_report)
            for uw in usage_report.warnings[:_MAX_USAGE_WARNINGS]:
                loc = _format_warning_location(uw.file_path, uw.line_number)
                warnings.append(f"[{uw.code}] {loc}: {uw.message}")
            if len(usage_report.warnings) > _MAX_USAGE_WARNINGS:
                omitted = len(usage_report.warnings) - _MAX_USAGE_WARNINGS
                warnings.append(f"Additional dependency usage warnings omitted ({omitted} more).")
        except Exception:  # noqa: BLE001 — isolate failures without exposing exception text
            usage_report = None
            usage_failed = True
            dependencies = base_dependencies
            warnings.append(_USAGE_FAILURE_WARNING)

        databases = detect_databases(files, deps)
        apis = detect_apis(files)
        llms = detect_llms(files, deps)
        agent_result = detect_agents_with_diagnostics(files, deps)
        agents = agent_result.matches
        for cfg_path in agent_result.diagnostics.mcp_config_error_files[:_MAX_SCAN_WARNINGS]:
            warnings.append(
                f"[mcp_config_error] {cfg_path}: Unable to parse MCP configuration file."
            )
        rag_components = detect_rag_components(files, deps)
        infrastructure = detect_infrastructure(files)

        total_lines = sum(f.line_count for f in files)
        summary = summarize_architecture(
            file_count=len(files),
            total_lines=total_lines,
            languages=languages,
            frameworks=frameworks,
            databases=databases,
            apis=apis,
            llms=llms,
            agents=agents,
            rag_components=rag_components,
            infrastructure=infrastructure,
        )

        coverage = _build_analysis_coverage(
            scan_result,
            agent_result.diagnostics,
            usage_report,
            usage_failed=usage_failed,
        )
        report = IntelligenceReport(
            project_id=pid,
            project_path=str(root),
            file_count=len(files),
            total_lines=total_lines,
            languages=languages,
            frameworks=frameworks,
            dependencies=dependencies,
            databases=databases,
            apis=apis,
            llms=llms,
            agents=agents,
            rag_components=rag_components,
            infrastructure=infrastructure,
            architecture_summary=summary,
            warnings=warnings,
        )
        report.findings = build_intelligence_findings(
            report,
            usage_report=usage_report,
            coverage=coverage,
        )
        return report


@lru_cache(maxsize=1)
def get_intelligence_service() -> IntelligenceService:
    return IntelligenceService()
