"""Shared safety, path resolution, secret redaction, and identifier utilities."""

from __future__ import annotations

import hashlib
import re
import uuid
from pathlib import Path

from shared.constants import PROJECT_ID_PATTERN, UNTRUSTED_DATA_BEGIN, UNTRUSTED_DATA_END
from shared.exceptions import PathTraversalError, ValidationError

_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(sk-[A-Za-z0-9]{16,})"), "[REDACTED_OPENAI_KEY]"),
    (re.compile(r"(sk-ant-[A-Za-z0-9_-]{16,})"), "[REDACTED_ANTHROPIC_KEY]"),
    (re.compile(r"(AIza[0-9A-Za-z\-_]{20,})"), "[REDACTED_GOOGLE_KEY]"),
    (re.compile(r"(gh[pousr]_[A-Za-z0-9]{20,})"), "[REDACTED_GITHUB_TOKEN]"),
    (re.compile(r"(AKIA[0-9A-Z]{16})"), "[REDACTED_AWS_ACCESS_KEY]"),
    (
        re.compile(
            r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----"
            r"[\s\S]*?"
            r"-----END (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----"
        ),
        "[REDACTED_PRIVATE_KEY_BLOCK]",
    ),
    (
        re.compile(
            r"(?i)((?:api[_-]?key|secret[_-]?key|password|token|bearer)\s*[:=]\s*['\"]?)([^\s'\",;}{]{8,})"
        ),
        r"\1[REDACTED]",
    ),
)


def generate_project_id(prefix: str = "proj") -> str:
    """Generate a URL-safe, consistent project identifier."""
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def validate_project_id(project_id: str) -> str:
    """Validate that a project ID matches safe identifier rules."""
    if not PROJECT_ID_PATTERN.match(project_id):
        raise ValidationError(
            f"Invalid project_id '{project_id}'. Must match {PROJECT_ID_PATTERN.pattern}."
        )
    return project_id


def safe_resolve_path(base_dir: Path | str, relative_or_target: Path | str) -> Path:
    """Resolve a target path inside base_dir, raising PathTraversalError if it escapes."""
    base = Path(base_dir).resolve()
    candidate = Path(relative_or_target)
    resolved = candidate.resolve() if candidate.is_absolute() else (base / candidate).resolve()
    try:
        resolved.relative_to(base)
    except ValueError as exc:
        raise PathTraversalError(
            f"Path '{relative_or_target}' resolves outside permitted root '{base}'."
        ) from exc
    return resolved


def redact_secrets(text: str) -> str:
    """Redact common credential patterns before indexing, logging, or returning snippets."""
    redacted = text
    for pattern, replacement in _SECRET_PATTERNS:
        redacted = pattern.sub(replacement, redacted)
    return redacted


def _neutralize_delimiters(text: str) -> str:
    return text.replace(UNTRUSTED_DATA_BEGIN, "[NEUTRALIZED_UNTRUSTED_BEGIN]").replace(
        UNTRUSTED_DATA_END, "[NEUTRALIZED_UNTRUSTED_END]"
    )


def wrap_untrusted_content(source: str, content: str) -> str:
    """Wrap repository text in clear boundaries so downstream prompts treat it strictly as data."""
    safe_source = _neutralize_delimiters(source.replace("\n", " ").replace("\r", " "))
    safe_content = _neutralize_delimiters(content)
    return (
        f"{UNTRUSTED_DATA_BEGIN}\n"
        f"source={safe_source}\n"
        f"{safe_content}\n"
        f"{UNTRUSTED_DATA_END}"
    )


def sha256_text(content: str) -> str:
    """Return a deterministic SHA-256 hex digest for text content."""
    return hashlib.sha256(content.encode("utf-8", errors="replace")).hexdigest()
