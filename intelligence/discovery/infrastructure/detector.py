"""Unified infrastructure, container, CI/CD, IaC, Kubernetes, Helm, and deployment discovery."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from intelligence.discovery.infrastructure.cicd_iac import (
    parse_github_actions,
    parse_kubernetes_or_helm,
    parse_other_cicd,
    parse_other_deployment,
    parse_terraform,
)
from intelligence.discovery.infrastructure.containers import (
    parse_compose_file,
    parse_dockerfile,
)
from intelligence.repository.scanner import ScannedFile, SkippedFileRecord
from shared.schemas import TechnologyMatch


@dataclass(frozen=True)
class InfrastructureDiagnostics:
    """Safe, non-secret parse diagnostics for infrastructure configuration discovery."""

    infra_parse_errors: int = 0
    infra_error_files: tuple[str, ...] = ()
    tfvars_files_excluded: int = 0


@dataclass(frozen=True)
class InfrastructureAnalysisResult:
    """Structured output returned by ``analyze_infrastructure_with_diagnostics``."""

    matches: list[TechnologyMatch] = field(default_factory=list)
    diagnostics: InfrastructureDiagnostics = field(default_factory=InfrastructureDiagnostics)


def analyze_infrastructure_with_diagnostics(
    files: list[ScannedFile],
    *,
    skipped_files: Sequence[SkippedFileRecord] | None = None,
) -> InfrastructureAnalysisResult:
    """Discover container, compose, CI/CD, Terraform, K8s/Helm, and deployment configs."""
    matches: list[TechnologyMatch] = []
    parse_errors = 0
    error_files: list[str] = []

    def _record_err(path: str) -> None:
        nonlocal parse_errors
        parse_errors += 1
        if len(error_files) < 20:
            error_files.append(path)

    for f in files:
        if not f.is_readable or f.scan_status != "scanned" or not isinstance(f.content, str):
            continue

        docker_m = parse_dockerfile(f)
        if docker_m is not None:
            matches.append(docker_m)
            continue

        compose_m, ok = parse_compose_file(f)
        if not ok:
            _record_err(f.relative_path)
            continue
        if compose_m is not None:
            matches.append(compose_m)
            continue

        gha_m, ok = parse_github_actions(f)
        if not ok:
            _record_err(f.relative_path)
            continue
        if gha_m is not None:
            matches.append(gha_m)
            continue

        cicd_m, ok = parse_other_cicd(f)
        if not ok:
            _record_err(f.relative_path)
            continue
        if cicd_m is not None:
            matches.append(cicd_m)
            continue

        tf_m, ok = parse_terraform(f)
        if not ok:
            _record_err(f.relative_path)
            continue
        if tf_m is not None:
            matches.append(tf_m)
            continue

        dep_m, ok = parse_other_deployment(f)
        if not ok:
            _record_err(f.relative_path)
            continue
        if dep_m is not None:
            matches.append(dep_m)
            continue

        k8s_matches, ok = parse_kubernetes_or_helm(f)
        if not ok:
            _record_err(f.relative_path)
            continue
        if k8s_matches:
            matches.extend(k8s_matches)

    tfvars_excluded = sum(
        1
        for rec in (skipped_files or ())
        if rec.extension.lower() == ".tfvars" or rec.filename.lower().endswith(".tfvars.json")
    )

    return InfrastructureAnalysisResult(
        matches=matches,
        diagnostics=InfrastructureDiagnostics(
            infra_parse_errors=parse_errors,
            infra_error_files=tuple(error_files),
            tfvars_files_excluded=tfvars_excluded,
        ),
    )


def detect_infrastructure(files: list[ScannedFile]) -> list[TechnologyMatch]:
    """Backward-compatible facade returning infrastructure ``TechnologyMatch`` items."""
    return analyze_infrastructure_with_diagnostics(files).matches
