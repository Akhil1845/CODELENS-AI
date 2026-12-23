"""Dependency vulnerability scanning (Trivy CLI integration + manifest inspection)."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from shared.enums import EvidenceStatus, SeverityLevel
from shared.schemas import Finding


def run_trivy_dependency_scan(project_id: str, project_path: Path) -> tuple[bool, list[Finding], str | None]:
    """Execute Trivy filesystem scanner when installed locally."""
    trivy_bin = shutil.which("trivy")
    if not trivy_bin:
        return False, [], "Trivy CLI not installed on PATH."
    try:
        proc = subprocess.run(  # noqa: S603
            [trivy_bin, "fs", "--format", "json", "--quiet", str(project_path)],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return False, [], proc.stderr.strip() or "Trivy returned non-zero status."
        data = json.loads(proc.stdout)
        findings: list[Finding] = []
        sev_map = {
            "CRITICAL": SeverityLevel.CRITICAL,
            "HIGH": SeverityLevel.HIGH,
            "MEDIUM": SeverityLevel.MEDIUM,
            "LOW": SeverityLevel.LOW,
        }
        for result in data.get("Results", []):
            target = str(result.get("Target", ""))
            for vuln in result.get("Vulnerabilities") or []:
                vuln_id = str(vuln.get("VulnerabilityID", "CVE"))
                findings.append(
                    Finding(
                        id=f"{project_id}:trivy:{vuln_id}:{vuln.get('PkgName', '')}",
                        title=f"{vuln_id} in {vuln.get('PkgName')}",
                        description=str(vuln.get("Title") or vuln.get("Description") or ""),
                        category="dependency_vulnerability",
                        severity=sev_map.get(str(vuln.get("Severity", "LOW")).upper(), SeverityLevel.LOW),
                        evidence_status=EvidenceStatus.RUNTIME_VERIFIED,
                        file_path=target,
                        recommendation=f"Upgrade to {vuln.get('FixedVersion')}" if vuln.get("FixedVersion") else None,
                    )
                )
        return True, findings, None
    except Exception as exc:
        return False, [], f"Trivy execution failed: {exc}"
