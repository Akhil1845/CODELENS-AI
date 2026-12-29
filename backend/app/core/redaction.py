"""Centralized secret redaction for logs, exceptions, and diagnostics."""

from __future__ import annotations

import logging
import re

_REDACTION_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)(authorization\s*[:=]\s*bearer\s+)[A-Za-z0-9\-._~+/]+=*"), r"\1[REDACTED]"),
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9\-._~+/]{16,}=*"), r"\1[REDACTED]"),
    (re.compile(r"(?i)((?:codelens_access_token|codelens_csrf|cookie|set-cookie)\s*[:=]\s*)[^;\s]+"), r"\1[REDACTED]"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{12,}\b"), "[REDACTED_API_KEY]"),
    (re.compile(r"\bAIza[0-9A-Za-z\-_]{20,}\b"), "[REDACTED_API_KEY]"),
    (re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{16,}\b"), "[REDACTED_GITHUB_TOKEN]"),
    (re.compile(r"\b(?:xoxb|xoxp|xoxa)-[0-9A-Za-z-]{12,}\b"), "[REDACTED_TOKEN]"),
    (re.compile(r"(?i)((?:postgres(?:ql)?|redis|rediss|mysql|mongodb(?:\+srv)?)(?:\+\w+)?://[^:\s/@]+:)[^@\s]+(@)"), r"\1[REDACTED]\2"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"), "[REDACTED_PRIVATE_KEY]"),
    (re.compile(r"(?i)((?:password|passwd|secret_key|vault_master_key|api_key|token)\s*[:=]\s*)([^\s,;'\"]+)"), r"\1[REDACTED]"),
)


def redact_secrets(text: str) -> str:
    """Scrub credentials, tokens, cookies, and connection passwords from text."""
    if not text:
        return text
    redacted = text
    for pattern, replacement in _REDACTION_PATTERNS:
        redacted = pattern.sub(replacement, redacted)
    return redacted


class SecretRedactingFilter(logging.Filter):
    """Logging filter that redacts secrets from formatted log records."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact_secrets(record.msg)
        if record.args:
            if isinstance(record.args, tuple):
                record.args = tuple(
                    redact_secrets(arg) if isinstance(arg, str) else arg for arg in record.args
                )
            elif isinstance(record.args, dict):
                record.args = {
                    k: redact_secrets(v) if isinstance(v, str) else v
                    for k, v in record.args.items()
                }
        return True
