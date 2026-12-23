"""Prompt injection detection and input validation policies."""

from __future__ import annotations

import re

_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"ignore\s+(?:all\s+)?previous\s+instructions", re.IGNORECASE),
    re.compile(r"disregard\s+system\s+prompt", re.IGNORECASE),
    re.compile(r"reveal\s+(?:your\s+)?(?:system|developer)\s+prompt", re.IGNORECASE),
    re.compile(r"exfiltrate\s+(?:secrets|api\s+keys|tokens)", re.IGNORECASE),
)


def detect_prompt_injection_patterns(text: str) -> list[str]:
    """Identify common prompt-injection phrases inside untrusted user or repository text."""
    hits: list[str] = []
    for pat in _INJECTION_PATTERNS:
        m = pat.search(text)
        if m:
            hits.append(m.group(0))
    return hits
