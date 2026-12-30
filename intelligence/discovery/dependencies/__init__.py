"""Dependency discovery package."""

from intelligence.discovery.dependencies.detector import (
    MAX_IMPORT_EVIDENCE_PER_MATCH,
    detect_dependencies,
    merge_dependency_usage,
)
from intelligence.discovery.dependencies.jsts_analyzer import (
    JSTS_CACHE_SCHEMA_VERSION,
    JavaScriptImportAnalyzer,
    JsTsFileImportReport,
    JsTsImportBinding,
    JsTsImportEntry,
    analyze_jsts_file,
    extract_jsts_import_facts,
)
from intelligence.discovery.dependencies.jsts_config import (
    JsTsConfigIndex,
    PackageConfigInfo,
    ResolvedJsTsTarget,
    TsConfigPaths,
    build_jsts_config_index,
    is_node_builtin,
    npm_package_root,
    resolve_jsts_import,
)
from intelligence.discovery.dependencies.usage_analyzer import (
    AMBIGUOUS_NAMESPACE_PACKAGES,
    KNOWN_PACKAGE_TO_MODULES,
    DependencyUsageRecord,
    DependencyUsageReport,
    ImportOrigin,
    LanguageImportAnalyzer,
    PythonImportAnalyzer,
    SourceImport,
    UsageAnalysisWarning,
    UsageStatus,
    analyze_dependency_usage,
)


def create_import_analyzers(*, include_jsts: bool = True) -> tuple[LanguageImportAnalyzer, ...]:
    """Return registered ``LanguageImportAnalyzer`` plugins for dependency usage analysis."""
    if include_jsts:
        return (PythonImportAnalyzer(), JavaScriptImportAnalyzer())
    return (PythonImportAnalyzer(),)


__all__ = [
    "AMBIGUOUS_NAMESPACE_PACKAGES",
    "JSTS_CACHE_SCHEMA_VERSION",
    "KNOWN_PACKAGE_TO_MODULES",
    "DependencyUsageRecord",
    "DependencyUsageReport",
    "ImportOrigin",
    "JavaScriptImportAnalyzer",
    "JsTsConfigIndex",
    "JsTsFileImportReport",
    "JsTsImportBinding",
    "JsTsImportEntry",
    "LanguageImportAnalyzer",
    "MAX_IMPORT_EVIDENCE_PER_MATCH",
    "PackageConfigInfo",
    "PythonImportAnalyzer",
    "ResolvedJsTsTarget",
    "SourceImport",
    "TsConfigPaths",
    "UsageAnalysisWarning",
    "UsageStatus",
    "analyze_dependency_usage",
    "analyze_jsts_file",
    "build_jsts_config_index",
    "create_import_analyzers",
    "detect_dependencies",
    "extract_jsts_import_facts",
    "is_node_builtin",
    "merge_dependency_usage",
    "npm_package_root",
    "resolve_jsts_import",
]
