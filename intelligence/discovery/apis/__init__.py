"""API discovery package."""

from intelligence.discovery.apis.clients import ClientRecord
from intelligence.discovery.apis.detector import (
    ApiAnalysisDiagnostics,
    ApiAnalysisResult,
    analyze_apis_with_diagnostics,
    detect_apis,
)
from intelligence.discovery.apis.routes import RouteRecord

__all__ = [
    "ApiAnalysisDiagnostics",
    "ApiAnalysisResult",
    "ClientRecord",
    "RouteRecord",
    "analyze_apis_with_diagnostics",
    "detect_apis",
]
