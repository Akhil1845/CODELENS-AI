"""API route and endpoint discovery from source files."""

from __future__ import annotations

import re

from intelligence.evidence.collector import make_line_evidence
from intelligence.repository.scanner import ScannedFile
from shared.enums import EvidenceStatus
from shared.schemas import TechnologyMatch

_API_PATTERNS: tuple[tuple[str, tuple[str, ...], re.Pattern[str]], ...] = (
    (
        "FastAPI / Starlette Route",
        (".py",),
        re.compile(r"@(?:router|app)\.(get|post|put|patch|delete|websocket)\(\s*['\"]([^'\"]+)['\"]"),
    ),
    (
        "Express Route",
        (".js", ".ts", ".jsx", ".tsx"),
        re.compile(r"\b(?:app|router)\.(get|post|put|patch|delete)\(\s*['\"]([^'\"]+)['\"]"),
    ),
    (
        "Flask Route",
        (".py",),
        re.compile(r"@(?:app|bp|blueprint)\.route\(\s*['\"]([^'\"]+)['\"]"),
    ),
)


def detect_apis(files: list[ScannedFile]) -> list[TechnologyMatch]:
    """Detect concrete HTTP endpoints defined in source code."""
    matches: list[TechnologyMatch] = []
    for f in files:
        if f.extension not in {".py", ".js", ".ts", ".jsx", ".tsx"}:
            continue
        for line_no, line in enumerate(f.content.splitlines(), start=1):
            for framework_label, exts, pattern in _API_PATTERNS:
                if f.extension not in exts:
                    continue
                m = pattern.search(line)
                if m:
                    route_label = " ".join(m.groups()).upper() if len(m.groups()) > 1 else m.group(1)
                    matches.append(
                        TechnologyMatch(
                            name=route_label,
                            category="api_endpoint",
                            status=EvidenceStatus.SOURCE_CONFIRMED,
                            evidence=[
                                make_line_evidence(
                                    f,
                                    line_number=line_no,
                                    snippet=line,
                                    collector="api_detector",
                                )
                            ],
                            notes=framework_label,
                        )
                    )
    return matches
