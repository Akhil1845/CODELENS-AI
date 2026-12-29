"""Database discovery package."""

from intelligence.discovery.databases.detector import (
    DatabaseAnalysisDiagnostics,
    DatabaseAnalysisResult,
    analyze_databases_with_diagnostics,
    detect_databases,
)
from intelligence.discovery.databases.schema_extractor import SchemaExtractionResult

__all__ = [
    "DatabaseAnalysisDiagnostics",
    "DatabaseAnalysisResult",
    "SchemaExtractionResult",
    "analyze_databases_with_diagnostics",
    "detect_databases",
]
