"""Automated Legal License Counsel & Policy Review Workflow (non-legal-advice policy check)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from security_qa.licenses.scanner import check_project_license

_POLICY_RESTRICTED_LICENSES: dict[str, set[str]] = {
    "permissive_only": {"GPL-2.0", "GPL-3.0", "AGPL-3.0", "SSPL-1.0", "LGPL-2.1", "LGPL-3.0"},
    "copyleft_restricted": {"GPL-3.0", "AGPL-3.0", "SSPL-1.0"},
    "commercial_ok": {"AGPL-3.0", "SSPL-1.0"},
}


def evaluate_legal_license_policy(
    project_id: str,
    workspace: Path,
    *,
    policy: str = "copyleft_restricted",
) -> dict[str, Any]:
    """Evaluate detected project licenses against an organizational licensing policy."""
    normalized_policy = policy if policy in _POLICY_RESTRICTED_LICENSES else "copyleft_restricted"
    restricted = _POLICY_RESTRICTED_LICENSES[normalized_policy]
    findings = check_project_license(project_id, workspace)

    flagged: list[dict[str, Any]] = []
    compliant: list[dict[str, Any]] = []
    for f in findings:
        file_text = ""
        if f.file_path:
            candidate = workspace / f.file_path
            if candidate.is_file():
                file_text = candidate.read_text(encoding="utf-8", errors="replace")
        text = f"{f.title} {f.description} {file_text}".upper()
        matched_restricted = [lic for lic in restricted if lic.upper() in text]
        entry = {
            "id": f.id,
            "title": f.title,
            "severity": f.severity.value,
            "file_path": f.file_path,
            "matched_restricted_licenses": matched_restricted,
            "recommendation": f.recommendation,
        }
        if matched_restricted or f.severity.value in {"high", "critical"}:
            flagged.append(entry)
        else:
            compliant.append(entry)

    return {
        "project_id": project_id,
        "policy": normalized_policy,
        "status": "counsel_review_required" if flagged else "policy_passed",
        "flagged_count": len(flagged),
        "compliant_count": len(compliant),
        "flagged_items": flagged,
        "compliant_items": compliant,
        "disclaimer": (
            "Automated software licensing policy check only — not formal legal advice. "
            "Consult qualified legal counsel before shipping flagged copyleft or unknown licenses."
        ),
    }
