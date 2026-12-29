"""Deterministic parser for pytest console reports supplied by users or CI."""

from __future__ import annotations

import re
from typing import Any

_SUMMARY = re.compile(r"=+ (?P<body>.*?\b(?:passed|failed|error|errors|skipped)\b.*?) =+\s*$")
_COUNT = re.compile(
    r"(?P<n>\d+) (?P<kind>passed|failed|errors?|skipped|xfailed|xpassed|warnings?|deselected)"
)
_DURATION = re.compile(r"in (?P<secs>[\d.]+)s")
_FAILED_LINE = re.compile(r"^(?P<kind>FAILED|ERROR) (?P<test>\S+)(?: - (?P<reason>.*))?$")


def parse_pytest_report(text: str) -> dict[str, Any]:
    """Extract counts and failing tests; ``recognized`` is False when no summary line exists."""
    counts: dict[str, int] = {}
    duration: float | None = None
    recognized = False
    failures: list[dict[str, str | None]] = []
    for raw in (text or "").splitlines():
        line = raw.strip()
        failed = _FAILED_LINE.match(line)
        if failed:
            failures.append(
                {
                    "kind": failed.group("kind").lower(),
                    "test": failed.group("test"),
                    "reason": failed.group("reason"),
                }
            )
            continue
        summary = _SUMMARY.match(line)
        if summary:
            recognized = True
            counts = {}
            for match in _COUNT.finditer(summary.group("body")):
                kind = match.group("kind")
                kind = {"error": "errors", "warning": "warnings"}.get(kind, kind)
                counts[kind] = int(match.group("n"))
            dur = _DURATION.search(summary.group("body"))
            duration = float(dur.group("secs")) if dur else None
    return {
        "recognized": recognized,
        "passed": counts.get("passed", 0),
        "failed": counts.get("failed", 0),
        "errors": counts.get("errors", 0),
        "skipped": counts.get("skipped", 0),
        "duration_seconds": duration,
        "failures": failures,
    }
