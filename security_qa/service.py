"""Central Security & QA service implementing SecurityQAServiceProtocol."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from security_qa.dependencies.sbom import generate_project_sbom
from security_qa.dependencies.scanner import run_trivy_dependency_scan
from security_qa.licenses.scanner import check_project_license
from security_qa.secrets.scanner import scan_secrets
from security_qa.security.static_scanners import (
    run_bandit_scanner,
    run_owasp_pattern_checks,
    run_semgrep_scanner,
)
from security_qa.test_generation.generator import generate_pytest_drafts
from security_qa.testing.runner import run_sandboxed_project_tests
from security_qa.threat_model.analyzer import synthesize_threat_model
from shared.enums import EvidenceStatus
from shared.schemas import Finding, SecurityScanReport, TestRunReport
from shared.utilities import validate_project_id


class SecurityQAService:
    """Coordinates static security scanning, secret detection, and sandboxed QA."""

    def scan_project(self, project_id: str, project_path: Path | str) -> SecurityScanReport:
        pid = validate_project_id(project_id)
        root = Path(project_path).resolve()

        scanners_executed: list[str] = ["secret_scanner", "owasp_pattern_scanner", "license_checker"]
        scanners_unavailable: dict[str, str] = {}
        findings: list[Finding] = []

        findings.extend(scan_secrets(pid, root))
        findings.extend(run_owasp_pattern_checks(pid, root))
        findings.extend(check_project_license(pid, root))

        bandit_ok, bandit_findings, bandit_err = run_bandit_scanner(pid, root)
        if bandit_ok:
            scanners_executed.append("bandit")
            findings.extend(bandit_findings)
        elif bandit_err:
            scanners_unavailable["bandit"] = bandit_err

        semgrep_ok, semgrep_findings, semgrep_err = run_semgrep_scanner(pid, root)
        if semgrep_ok:
            scanners_executed.append("semgrep")
            findings.extend(semgrep_findings)
        elif semgrep_err:
            scanners_unavailable["semgrep"] = semgrep_err

        trivy_ok, trivy_findings, trivy_err = run_trivy_dependency_scan(pid, root)
        if trivy_ok:
            scanners_executed.append("trivy")
            findings.extend(trivy_findings)
        elif trivy_err:
            scanners_unavailable["trivy"] = trivy_err

        findings.extend(synthesize_threat_model(pid, findings))

        return SecurityScanReport(
            project_id=pid,
            scanners_executed=scanners_executed,
            scanners_unavailable=scanners_unavailable,
            findings=findings,
            status=EvidenceStatus.SOURCE_CONFIRMED if root.exists() else EvidenceStatus.NOT_DETECTED,
        )

    def run_tests(self, project_id: str, project_path: Path | str) -> TestRunReport:
        pid = validate_project_id(project_id)
        return run_sandboxed_project_tests(pid, Path(project_path).resolve())

    def generate_test_drafts(
        self, project_id: str, project_path: Path | str, *, target_file: str | None = None
    ) -> dict[str, object]:
        pid = validate_project_id(project_id)
        return generate_pytest_drafts(pid, Path(project_path).resolve(), target_file=target_file)

    def generate_sbom(self, project_id: str, project_path: Path | str) -> dict[str, object]:
        pid = validate_project_id(project_id)
        return generate_project_sbom(pid, Path(project_path).resolve())


@lru_cache(maxsize=1)
def get_security_qa_service() -> SecurityQAService:
    return SecurityQAService()
