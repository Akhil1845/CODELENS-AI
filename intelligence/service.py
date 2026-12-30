"""Central Project Intelligence service implementing IntelligenceServiceProtocol."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path

from intelligence.architecture.analyzer import summarize_architecture
from intelligence.architecture.mermaid import render_architecture_diagrams
from intelligence.architecture.module_graph import build_module_architecture_graph
from intelligence.architecture.relationships import build_architecture_relationships
from intelligence.cache.orchestrator import collect_incremental_facts
from intelligence.cache.store import (
    IncrementalCacheStore,
    get_incremental_cache_store,
)
from intelligence.discovery.agents.detector import (
    AgentDetectionDiagnostics,
    detect_agents_with_diagnostics,
)
from intelligence.discovery.apis.detector import (
    ApiAnalysisDiagnostics,
    analyze_apis_with_diagnostics,
)
from intelligence.discovery.auth.detector import discover_auth_architecture
from intelligence.discovery.databases.detector import (
    DatabaseAnalysisDiagnostics,
    analyze_databases_with_diagnostics,
)
from intelligence.discovery.dependencies.detector import merge_dependency_usage
from intelligence.discovery.dependencies.usage_analyzer import (
    DependencyUsageReport,
    analyze_dependency_usage,
)
from intelligence.discovery.frameworks.detector import detect_frameworks
from intelligence.discovery.infrastructure.detector import (
    InfrastructureDiagnostics,
)
from intelligence.discovery.languages.detector import detect_languages
from intelligence.discovery.llms.detector import detect_llms
from intelligence.discovery.rag.detector import detect_rag_components
from intelligence.discovery.testing.detector import (
    TestingDiagnostics,
    analyze_testing_with_diagnostics,
)
from intelligence.reports.builder import AnalysisCoverage, build_intelligence_findings
from intelligence.repository.scanner import RepositoryScanResult, scan_repository
from intelligence.scanners.manifest_parser import parse_manifests, to_dependency_matches
from shared.schemas import IntelligenceReport, TechnologyMatch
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


def _merge_framework_matches(
    api_frameworks: list[TechnologyMatch],
    rule_frameworks: list[TechnologyMatch],
) -> list[TechnologyMatch]:
    """Deduplicate frameworks, preferring richer AST-backed API framework entries."""
    merged: list[TechnologyMatch] = []
    seen: set[tuple[str, str]] = set()
    for match in [*api_frameworks, *rule_frameworks]:
        key = (match.name.strip().lower(), match.category)
        if key in seen:
            continue
        seen.add(key)
        merged.append(match)
    return merged


def _build_analysis_coverage(
    scan_result: RepositoryScanResult,
    agent_diag: AgentDetectionDiagnostics,
    api_diag: ApiAnalysisDiagnostics,
    db_diag: DatabaseAnalysisDiagnostics,
    infra_diag: InfrastructureDiagnostics,
    test_diag: TestingDiagnostics,
    usage_report: DependencyUsageReport | None,
    *,
    usage_failed: bool,
    extra_python_parse_errors: int = 0,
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
    py_parse_errors = max(
        agent_diag.python_parse_errors,
        api_diag.python_parse_errors,
        db_diag.python_parse_errors,
        extra_python_parse_errors,
    )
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
        api_spec_parse_errors=api_diag.api_spec_parse_errors,
        api_spec_error_files=api_diag.api_spec_error_files,
        schema_parse_errors=db_diag.schema_parse_errors,
        schema_error_files=db_diag.schema_error_files,
        infra_parse_errors=infra_diag.infra_parse_errors,
        infra_error_files=infra_diag.infra_error_files,
        test_parse_errors=test_diag.test_parse_errors,
        test_error_files=test_diag.test_error_files,
        tfvars_files_excluded=infra_diag.tfvars_files_excluded,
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

    def __init__(
        self,
        *,
        cache_dir: Path | str | None = None,
        enable_cache: bool = True,
        analyzer_versions: Mapping[str, str] | None = None,
        context_key: str = "default",
    ) -> None:
        self._enable_cache = enable_cache
        self._analyzer_versions = dict(analyzer_versions) if analyzer_versions is not None else None
        self._context_key = context_key
        self._cache_store: IncrementalCacheStore | None = (
            IncrementalCacheStore(cache_dir) if cache_dir is not None else None
        )

    def analyze_project(
        self,
        project_id: str,
        project_path: Path | str,
        *,
        use_cache: bool | None = None,
        max_file_bytes: int | None = None,
    ) -> IntelligenceReport:
        pid = validate_project_id(project_id)
        root = Path(project_path).resolve()
        scan_result = scan_repository(root, max_bytes=max_file_bytes)
        cache_active = self._enable_cache if use_cache is None else use_cache
        store = (
            self._cache_store
            if self._cache_store is not None
            else (get_incremental_cache_store() if cache_active else None)
        )
        facts_bundle = collect_incremental_facts(
            project_id=pid,
            project_root=root,
            files=scan_result.files,
            skipped_files=scan_result.skipped_files,
            store=store,
            enable_cache=cache_active,
            analyzer_versions=self._analyzer_versions,
            context_key=self._context_key,
            manifest_parser=parse_manifests,
        )
        files = facts_bundle.ordered_files
        manifest_result = facts_bundle.manifest_result
        deps = manifest_result.dependencies

        warnings: list[str] = [] if files else [f"No indexable files discovered under '{root}'."]
        warnings.extend(facts_bundle.warnings)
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
        rule_frameworks = detect_frameworks(files, deps)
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

        db_result = analyze_databases_with_diagnostics(
            files,
            deps,
            precomputed_schema=facts_bundle.schema_result,
        )
        databases = db_result.matches
        for schema_path in db_result.diagnostics.schema_error_files[:_MAX_SCAN_WARNINGS]:
            warnings.append(f"[schema_error] {schema_path}: Unable to parse database schema file.")

        api_result = analyze_apis_with_diagnostics(
            files,
            deps,
            precomputed_specs=facts_bundle.api_specs,
        )
        apis = api_result.endpoint_matches
        for spec_path in api_result.diagnostics.api_spec_error_files[:_MAX_SCAN_WARNINGS]:
            warnings.append(f"[api_spec_error] {spec_path}: Unable to parse API specification file.")

        auth_matches = discover_auth_architecture(files, deps, routes=api_result.routes)
        test_result = analyze_testing_with_diagnostics(files, deps)
        for test_path in test_result.diagnostics.test_error_files[:_MAX_SCAN_WARNINGS]:
            warnings.append(
                f"[test_error] {test_path}: Unable to parse test file or configuration."
            )
        frameworks = (
            _merge_framework_matches(api_result.framework_matches, rule_frameworks)
            + api_result.client_matches
            + api_result.spec_matches
            + auth_matches
            + test_result.matches
        )

        llms = detect_llms(files, deps)
        agent_result = detect_agents_with_diagnostics(files, deps)
        agents = agent_result.matches
        for cfg_path in agent_result.diagnostics.mcp_config_error_files[:_MAX_SCAN_WARNINGS]:
            warnings.append(
                f"[mcp_config_error] {cfg_path}: Unable to parse MCP configuration file."
            )
        rag_components = detect_rag_components(files, deps)
        infra_result = facts_bundle.infra_result
        infrastructure = infra_result.matches
        for infra_path in infra_result.diagnostics.infra_error_files[:_MAX_SCAN_WARNINGS]:
            warnings.append(
                f"[infra_error] {infra_path}: Unable to parse infrastructure configuration file."
            )

        arch_graph = build_architecture_relationships(
            files=files,
            routes=api_result.routes,
            clients=api_result.clients,
            databases=databases,
            schema=db_result.schema,
        )
        has_incomplete_inputs = (
            bool(scan_result.errors)
            or usage_failed
            or agent_result.diagnostics.python_parse_errors > 0
            or api_result.diagnostics.python_parse_errors > 0
            or db_result.diagnostics.python_parse_errors > 0
            or infra_result.diagnostics.infra_parse_errors > 0
            or test_result.diagnostics.test_parse_errors > 0
            or api_result.diagnostics.api_spec_parse_errors > 0
            or db_result.diagnostics.schema_parse_errors > 0
        )
        module_graph = build_module_architecture_graph(
            files=files,
            deps=deps,
            usage_report=usage_report,
            arch_graph=arch_graph,
            routes=api_result.routes,
            clients=api_result.clients,
            databases=databases,
            schema=db_result.schema,
            test_matches=test_result.matches,
            infrastructure=infrastructure,
            agents=agents,
            incomplete_analysis=has_incomplete_inputs,
            import_facts_by_file=facts_bundle.import_facts_by_file,
        )
        mermaid_diagrams = render_architecture_diagrams(module_graph)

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
            architecture_flow_count=len(arch_graph.flows),
            cycle_count=len(module_graph.cycles),
            layer_violation_count=len(module_graph.layer_violations),
            pattern_names=tuple(p.name for p in module_graph.patterns),
        )

        coverage = _build_analysis_coverage(
            scan_result,
            agent_result.diagnostics,
            api_result.diagnostics,
            db_result.diagnostics,
            infra_result.diagnostics,
            test_result.diagnostics,
            usage_report,
            usage_failed=usage_failed,
            extra_python_parse_errors=module_graph.stats.python_parse_errors,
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
            architecture_relationships=arch_graph,
            module_graph=module_graph,
            mermaid_diagrams=mermaid_diagrams,
            cache_stats=facts_bundle.stats,
        )
        return report

    def build_architecture_diagrams(
        self,
        project_id: str,
        project_path: Path | str,
        *,
        use_cache: bool | None = None,
        max_file_bytes: int | None = None,
    ) -> dict[str, str]:
        """Build deterministic Phase E Mermaid architecture diagrams for a workspace."""
        pid = validate_project_id(project_id)
        root = Path(project_path).resolve()
        scan_result = scan_repository(root, max_bytes=max_file_bytes)
        cache_active = self._enable_cache if use_cache is None else use_cache
        store = (
            self._cache_store
            if self._cache_store is not None
            else (get_incremental_cache_store() if cache_active else None)
        )
        facts_bundle = collect_incremental_facts(
            project_id=pid,
            project_root=root,
            files=scan_result.files,
            skipped_files=scan_result.skipped_files,
            store=store,
            enable_cache=cache_active,
            analyzer_versions=self._analyzer_versions,
            context_key=self._context_key,
            manifest_parser=parse_manifests,
        )
        files = facts_bundle.ordered_files
        deps = facts_bundle.manifest_result.dependencies
        usage_report = analyze_dependency_usage(files, deps)
        db_result = analyze_databases_with_diagnostics(
            files, deps, precomputed_schema=facts_bundle.schema_result
        )
        api_result = analyze_apis_with_diagnostics(
            files, deps, precomputed_specs=facts_bundle.api_specs
        )
        test_result = analyze_testing_with_diagnostics(files, deps)
        arch_graph = build_architecture_relationships(
            files=files,
            routes=api_result.routes,
            clients=api_result.clients,
            databases=db_result.matches,
            schema=db_result.schema,
        )
        module_graph = build_module_architecture_graph(
            files=files,
            deps=deps,
            usage_report=usage_report,
            arch_graph=arch_graph,
            routes=api_result.routes,
            clients=api_result.clients,
            databases=db_result.matches,
            schema=db_result.schema,
            test_matches=test_result.matches,
            infrastructure=[],
            agents=[],
            incomplete_analysis=bool(scan_result.errors),
            import_facts_by_file=facts_bundle.import_facts_by_file,
        )
        return render_architecture_diagrams(module_graph)


@lru_cache(maxsize=1)
def get_intelligence_service() -> IntelligenceService:
    return IntelligenceService()
