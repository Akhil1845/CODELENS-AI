"""Central Project Intelligence service implementing IntelligenceServiceProtocol."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from intelligence.architecture.analyzer import summarize_architecture
from intelligence.discovery.agents.detector import detect_agents
from intelligence.discovery.apis.detector import detect_apis
from intelligence.discovery.databases.detector import detect_databases
from intelligence.discovery.dependencies.detector import detect_dependencies
from intelligence.discovery.frameworks.detector import detect_frameworks
from intelligence.discovery.infrastructure.detector import detect_infrastructure
from intelligence.discovery.languages.detector import detect_languages
from intelligence.discovery.llms.detector import detect_llms
from intelligence.discovery.rag.detector import detect_rag_components
from intelligence.reports.builder import build_intelligence_findings
from intelligence.repository.scanner import scan_repository_files
from intelligence.scanners.manifest_parser import parse_declared_dependencies
from shared.schemas import IntelligenceReport
from shared.utilities import validate_project_id


class IntelligenceService:
    """Runs static project discovery with zero untrusted code execution."""

    def analyze_project(self, project_id: str, project_path: Path | str) -> IntelligenceReport:
        pid = validate_project_id(project_id)
        root = Path(project_path).resolve()
        files = scan_repository_files(root)
        deps = parse_declared_dependencies(files)

        languages = detect_languages(files)
        frameworks = detect_frameworks(files, deps)
        dependencies = detect_dependencies(files)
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
            warnings=[] if files else [f"No indexable files discovered under '{root}'."],
        )
        report.findings = build_intelligence_findings(report)
        return report


@lru_cache(maxsize=1)
def get_intelligence_service() -> IntelligenceService:
    return IntelligenceService()
