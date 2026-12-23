"""Evidence construction helpers for static intelligence detections."""

from __future__ import annotations

from intelligence.repository.scanner import ScannedFile
from shared.enums import EvidenceStatus
from shared.schemas import EvidenceItem


def make_line_evidence(
    file: ScannedFile,
    *,
    line_number: int,
    snippet: str,
    collector: str,
    status: EvidenceStatus = EvidenceStatus.SOURCE_CONFIRMED,
    confidence: float = 0.95,
) -> EvidenceItem:
    """Create a line-referenced EvidenceItem from a scanned file."""
    return EvidenceItem(
        source=f"{file.relative_path}:{line_number}",
        file_path=file.relative_path,
        line_start=line_number,
        line_end=line_number,
        snippet=snippet.strip()[:220],
        status=status,
        confidence=confidence,
        collector=collector,
    )
