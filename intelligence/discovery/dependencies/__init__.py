"""Dependency discovery package."""

from intelligence.discovery.dependencies.detector import detect_dependencies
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
    "PythonImportAnalyzer",
    "SourceImport",
    "UsageAnalysisWarning",
    "UsageStatus",
    "analyze_dependency_usage",
    "detect_dependencies",
]
