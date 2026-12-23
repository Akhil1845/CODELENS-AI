"""License presence and manifest metadata scanner."""

from __future__ import annotations

from pathlib import Path

from shared.enums import EvidenceStatus, SeverityLevel
from shared.schemas import Finding


def check_project_license(project_id: str, project_path: Path) -> list[Finding]:
    """Check whether a LICENSE file exists in the repository root."""
    if not project_path.exists():
        return []
    license_files = [
        p for p in project_path.iterdir() if p.is_file() and p.name.upper().startswith("LICENSE")
    ]
    if license_files:
        return [
            Finding(
                id=f"{project_id}:license:present",
                title=f"License file detected: {license_files[0].name}",
                description="Repository includes an explicit license file.",
                category="license",
                severity=SeverityLevel.INFO,
                evidence_status=EvidenceStatus.CONFIGURATION_CONFIRMED,
                file_path=license_files[0].name,
            )
        ]
    return [
        Finding(
            id=f"{project_id}:license:missing",
            title="No top-level LICENSE file detected",
            description="Project root does not contain a LICENSE file.",
            category="license",
            severity=SeverityLevel.LOW,
            evidence_status=EvidenceStatus.NOT_DETECTED,
            recommendation="Add an explicit LICENSE file defining distribution terms.",
        )
    ]
