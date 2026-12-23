"""Static secret scanner emitting line-level findings with masked excerpts."""

from __future__ import annotations

import re
from pathlib import Path

from shared.constants import IGNORED_DIRECTORIES
from shared.enums import EvidenceStatus, SeverityLevel
from shared.schemas import EvidenceItem, Finding
from shared.utilities import redact_secrets

_SECRET_RULES: tuple[tuple[str, re.Pattern[str], SeverityLevel], ...] = (
    ("OpenAI-style API key", re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"), SeverityLevel.CRITICAL),
    ("Anthropic API key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}\b"), SeverityLevel.CRITICAL),
    ("AWS Access Key ID", re.compile(r"\bAKIA[0-9A-Z]{16}\b"), SeverityLevel.CRITICAL),
    ("GitHub Token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"), SeverityLevel.CRITICAL),
    (
        "Private Key Material",
        re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH )?PRIVATE KEY-----"),
        SeverityLevel.CRITICAL,
    ),
)


def scan_secrets(project_id: str, project_path: Path) -> list[Finding]:
    """Scan workspace files for accidental hardcoded secrets (always redacting matches)."""
    findings: list[Finding] = []
    if not project_path.exists():
        return findings

    for item in sorted(project_path.rglob("*")):
        if not item.is_file() or item.is_symlink():
            continue
        if any(part in IGNORED_DIRECTORIES for part in item.parts):
            continue
        if item.name == ".env.example":
            continue
        if item.stat().st_size > 1024 * 1024:
            continue

        rel = item.relative_to(project_path).as_posix()
        text = item.read_text(encoding="utf-8", errors="replace")
        for line_no, line in enumerate(text.splitlines(), start=1):
            for label, pattern, severity in _SECRET_RULES:
                if pattern.search(line):
                    masked = redact_secrets(line.strip())[:160]
                    findings.append(
                        Finding(
                            id=f"{project_id}:secret:{rel}:{line_no}",
                            title=f"Potential hardcoded {label}",
                            description=f"Pattern matching {label} found in {rel}:{line_no}.",
                            category="secret_exposure",
                            severity=severity,
                            evidence_status=EvidenceStatus.SOURCE_CONFIRMED,
                            file_path=rel,
                            line_start=line_no,
                            line_end=line_no,
                            recommendation="Remove secret from source control, rotate credential, and load via environment variables.",
                            evidence=[
                                EvidenceItem(
                                    source=f"{rel}:{line_no}",
                                    file_path=rel,
                                    line_start=line_no,
                                    line_end=line_no,
                                    snippet=masked,
                                    status=EvidenceStatus.SOURCE_CONFIRMED,
                                    confidence=0.95,
                                    collector="secret_scanner",
                                )
                            ],
                        )
                    )
    return findings
