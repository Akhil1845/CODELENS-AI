"""Refactoring suggestion generator based on function length and structure."""

from __future__ import annotations

from shared.enums import EvidenceStatus, SeverityLevel
from shared.schemas import CodeSymbol, Finding


def build_refactoring_suggestions(symbols: list[CodeSymbol]) -> list[Finding]:
    suggestions: list[Finding] = []
    for sym in symbols:
        if sym.kind in {"function", "method"}:
            length = sym.line_end - sym.line_start + 1
            if length > 60:
                suggestions.append(
                    Finding(
                        id=f"refactor:length:{sym.file_path}:{sym.name}:{sym.line_start}",
                        title=f"Consider splitting '{sym.name}' ({length} lines)",
                        description=f"'{sym.name}' spans {length} lines ({sym.line_start}-{sym.line_end}).",
                        category="refactoring",
                        severity=SeverityLevel.LOW,
                        evidence_status=EvidenceStatus.SOURCE_CONFIRMED,
                        file_path=sym.file_path,
                        line_start=sym.line_start,
                        line_end=sym.line_end,
                        recommendation="Extract cohesive sub-steps into smaller helper functions.",
                    )
                )
    return suggestions
