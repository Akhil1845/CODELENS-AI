"""Evidence construction helpers for static intelligence detections."""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

from intelligence.repository.scanner import ScannedFile
from shared.enums import EvidenceStatus
from shared.schemas import EvidenceItem
from shared.utilities import redact_secrets

# Intelligence-local supplements for credential forms not covered by shared redact_secrets():
# 1. URL userinfo (user:pass@ or token@) across HTTP(S), DB, cache, and broker schemes.
_URL_USERINFO_RE = re.compile(
    r"(\b(?:https?|postgres(?:ql)?(?:\+[A-Za-z0-9_]+)?|rediss?|mongodb(?:\+srv)?|"
    r"mysql(?:\+[A-Za-z0-9_]+)?|amqps?|ftps?)://)"
    r"([^/\s'\"`?#]+@)"
    r"([^\s'\"`/?#]*)",
    re.IGNORECASE,
)
# 2. Incomplete or single-line private-key headers lacking a closing END marker.
_INCOMPLETE_PRIVATE_KEY_RE = re.compile(
    r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----[\s\S]*"
)
# 3. Groq API keys (not currently covered by shared redact_secrets()).
_GROQ_KEY_RE = re.compile(r"\bgsk_[A-Za-z0-9]{16,}\b")
# 4. OpenAI project/service-account keys (not covered by shared redact_secrets()).
_OPENAI_PREFIXED_KEY_RE = re.compile(
    r"(?<![A-Za-z0-9])sk-(?:proj|svcacct)-[A-Za-z0-9_-]{12,}"
)


def normalize_line_number(line_number: int | None) -> int | None:
    """Return a positive 1-indexed line number, or ``None`` when unavailable."""
    if isinstance(line_number, int) and not isinstance(line_number, bool) and line_number >= 1:
        return line_number
    return None


def format_evidence_source(file_path: str, line_number: int | None) -> str:
    """Format a source reference without ever emitting ``:None``."""
    line_no = normalize_line_number(line_number)
    return f"{file_path}:{line_no}" if line_no is not None else file_path


def sanitize_snippet(snippet: str | None, *, max_length: int = 220) -> str | None:
    """Redact credentials before truncating an optional evidence snippet.

    Applies local URL-userinfo and incomplete private-key header redaction
    alongside ``shared.utilities.redact_secrets()`` without modifying ``shared/``.
    """
    if snippet is None:
        return None
    stripped = snippet.strip()
    if not stripped:
        return None
    # Redact all forms before slicing so credentials crossing max_length cannot leak.
    redacted = _URL_USERINFO_RE.sub(r"\1[REDACTED]@\3", stripped)
    redacted = _OPENAI_PREFIXED_KEY_RE.sub("[REDACTED_OPENAI_KEY]", redacted)
    redacted = _GROQ_KEY_RE.sub("[REDACTED_GROQ_KEY]", redacted)
    redacted = redact_secrets(redacted)
    redacted = _INCOMPLETE_PRIVATE_KEY_RE.sub("[REDACTED_PRIVATE_KEY]", redacted)
    return redacted[:max_length]


def sanitize_version(raw_version: str | None, *, max_length: int = 64) -> str | None:
    """Return a clean, secret-free manifest version specifier, or ``None``."""
    if not raw_version or not isinstance(raw_version, str):
        return None
    cleaned = raw_version.strip()
    if not cleaned or "://" in cleaned:
        return None
    sanitized = sanitize_snippet(cleaned, max_length=max_length)
    if not sanitized or "REDACTED" in sanitized:
        return None
    return sanitized


def pick_manifest_version(versions: Iterable[str | None]) -> str | None:
    """Return the manifest version only when all valid candidates agree unambiguously."""
    distinct = sorted({v for raw in versions if (v := sanitize_version(raw)) is not None})
    if len(distinct) == 1:
        return distinct[0]
    return None


def make_line_evidence(
    file: ScannedFile,
    *,
    line_number: int | None,
    snippet: str | None = None,
    collector: str,
    status: EvidenceStatus = EvidenceStatus.SOURCE_CONFIRMED,
    confidence: float = 0.95,
    details: dict[str, Any] | None = None,
) -> EvidenceItem:
    """Create a redacted, provenance-preserving EvidenceItem from a scanned file."""
    line_no = normalize_line_number(line_number)
    return EvidenceItem(
        source=format_evidence_source(file.relative_path, line_no),
        file_path=file.relative_path,
        line_start=line_no,
        line_end=line_no,
        snippet=sanitize_snippet(snippet),
        status=status,
        confidence=confidence,
        collector=collector,
        details=dict(details) if details is not None else {},
    )
