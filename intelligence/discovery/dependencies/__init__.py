"""Dependency discovery package."""

from intelligence.discovery.dependencies.detector import (
    MAX_IMPORT_EVIDENCE_PER_MATCH,
    detect_dependencies,
    merge_dependency_usage,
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

__all__ = [
    "AMBIGUOUS_NAMESPACE_PACKAGES",
    "KNOWN_PACKAGE_TO_MODULES",
    "DependencyUsageRecord",
    "DependencyUsageReport",
    "ImportOrigin",
    "LanguageImportAnalyzer",
    "MAX_IMPORT_EVIDENCE_PER_MATCH",
    "PythonImportAnalyzer",
    "SourceImport",
    "UsageAnalysisWarning",
    "UsageStatus",
    "analyze_dependency_usage",
    "detect_dependencies",
    "merge_dependency_usage",
]
