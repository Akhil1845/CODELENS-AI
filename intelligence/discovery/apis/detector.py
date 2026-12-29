"""Unified API framework, endpoint, outbound client, and specification discovery facade."""

from __future__ import annotations

from dataclasses import dataclass, field

from intelligence.discovery.apis.clients import ClientRecord, discover_api_clients
from intelligence.discovery.apis.routes import RouteRecord, analyze_api_frameworks_and_routes
from intelligence.discovery.apis.specs import discover_api_specs
from intelligence.repository.scanner import ScannedFile
from intelligence.scanners.manifest_parser import DeclaredDependency
from shared.schemas import TechnologyMatch


@dataclass(frozen=True)
class ApiAnalysisDiagnostics:
    """Safe, non-secret parse diagnostics for API analysis."""

    python_parse_errors: int = 0
    python_parse_error_files: tuple[str, ...] = ()
    api_spec_parse_errors: int = 0
    api_spec_error_files: tuple[str, ...] = ()
    routes_truncated: bool = False


@dataclass(frozen=True)
class ApiAnalysisResult:
    """Structured result covering endpoints, frameworks, clients, and specs."""

    endpoint_matches: list[TechnologyMatch] = field(default_factory=list)
    framework_matches: list[TechnologyMatch] = field(default_factory=list)
    client_matches: list[TechnologyMatch] = field(default_factory=list)
    spec_matches: list[TechnologyMatch] = field(default_factory=list)
    routes: list[RouteRecord] = field(default_factory=list)
    clients: list[ClientRecord] = field(default_factory=list)
    diagnostics: ApiAnalysisDiagnostics = field(default_factory=ApiAnalysisDiagnostics)


def analyze_apis_with_diagnostics(
    files: list[ScannedFile],
    deps: list[DeclaredDependency] | None = None,
    *,
    precomputed_specs: tuple[list[TechnologyMatch], int, list[str]] | None = None,
) -> ApiAnalysisResult:
    """Discover API frameworks, endpoints, outbound clients, and local API specs."""
    dep_list = deps or []
    endpoints, frameworks, routes, py_errs, py_err_files, routes_trunc = (
        analyze_api_frameworks_and_routes(files, dep_list)
    )
    client_matches, client_records = discover_api_clients(files, dep_list)
    spec_matches, spec_errs, spec_err_files = (
        precomputed_specs if precomputed_specs is not None else discover_api_specs(files)
    )
    return ApiAnalysisResult(
        endpoint_matches=endpoints,
        framework_matches=frameworks,
        client_matches=client_matches,
        spec_matches=spec_matches,
        routes=routes,
        clients=client_records,
        diagnostics=ApiAnalysisDiagnostics(
            python_parse_errors=py_errs,
            python_parse_error_files=tuple(py_err_files),
            api_spec_parse_errors=spec_errs,
            api_spec_error_files=tuple(spec_err_files),
            routes_truncated=routes_trunc,
        ),
    )


def detect_apis(files: list[ScannedFile]) -> list[TechnologyMatch]:
    """Backward-compatible facade returning HTTP/WebSocket endpoint matches only."""
    return analyze_apis_with_diagnostics(files, []).endpoint_matches
