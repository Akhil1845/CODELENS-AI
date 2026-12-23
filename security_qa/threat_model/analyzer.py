"""Threat model and vulnerability helpers."""

from __future__ import annotations

from shared.enums import EvidenceStatus, SeverityLevel
from shared.schemas import Finding


def synthesize_threat_model(project_id: str, security_findings: list[Finding]) -> list[Finding]:
    """Summarize confirmed attack surfaces strictly from observed security findings."""
    categories = {f.category for f in security_findings}
    observations: list[Finding] = []
    if "secret_exposure" in categories:
        observations.append(
            Finding(
                id=f"{project_id}:threat:secrets",
                title="Credential exposure surface",
                description="One or more potential credentials were detected in repository files.",
                category="threat_model",
                severity=SeverityLevel.HIGH,
                evidence_status=EvidenceStatus.SOURCE_CONFIRMED,
                recommendation="Revoke exposed credentials and enforce secret scanning pre-commit hooks.",
            )
        )
    if "owasp_static_check" in categories:
        observations.append(
            Finding(
                id=f"{project_id}:threat:code_injection",
                title="Dynamic execution / injection risk surface",
                description="Unsafe execution sinks (eval/exec/shell=True/pickle) were observed in source.",
                category="threat_model",
                severity=SeverityLevel.HIGH,
                evidence_status=EvidenceStatus.SOURCE_CONFIRMED,
                recommendation="Eliminate dynamic code/shell evaluation on untrusted inputs.",
            )
        )
    return observations
