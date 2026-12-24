"""Central Project Intelligence service implementing IntelligenceServiceProtocol."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from intelligence.architecture.analyzer import summarize_architecture
from intelligence.discovery.agents.detector import detect_agents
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
from intelligence.reports.builder import build_intelligence_findings
from intelligence.repository.scanner import scan_repository_files
from intelligence.scanners.manifest_parser import parse_manifests, to_dependency_matches
from shared.schemas import IntelligenceReport
from shared.utilities import validate_project_id

_MAX_MANIFEST_WARNINGS = 20
_MAX_USAGE_WARNINGS = 20
_USAGE_FAILURE_WARNING = (
    "Dependency usage analysis failed; retaining manifest-only dependency results."
)


def _format_warning_location(file_path: str, line_number: int | None) -> str:
    return f"{file_path}:{line_number}" if line_number is not None else file_path


class IntelligenceService:
    """Runs static project discovery with zero untrusted code execution."""

    def analyze_project(self, project_id: str, project_path: Path | str) -> IntelligenceReport:
        pid = validate_project_id(project_id)
        root = Path(project_path).resolve()
        files = scan_repository_files(root)
        manifest_result = parse_manifests(files)
        deps = manifest_result.dependencies

        warnings: list[str] = [] if files else [f"No indexable files discovered under '{root}'."]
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
            dependencies = base_dependencies
            warnings.append(_USAGE_FAILURE_WARNING)

        databases = detect_databases(files, deps)
        apis = detect_apis(files)
        llms = detect_llms(files, deps)
        agents = detect_agents(files, deps)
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
        report.findings = build_intelligence_findings(report, usage_report=usage_report)
        return report


@lru_cache(maxsize=1)
def get_intelligence_service() -> IntelligenceService:
    return IntelligenceService()
