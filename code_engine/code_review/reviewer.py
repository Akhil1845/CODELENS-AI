"""Static AST-backed code review rules."""

from __future__ import annotations

from shared.enums import EvidenceStatus, SeverityLevel
from shared.schemas import CodeSymbol, Finding


def review_symbols_and_ast(symbols: list[CodeSymbol]) -> list[Finding]:
    """Identify overly complex functions or long methods backed by exact line spans."""
    findings: list[Finding] = []
    for sym in symbols:
        if sym.complexity >= 10:
            findings.append(
                Finding(
                    id=f"complexity:{sym.file_path}:{sym.name}:{sym.line_start}",
                    title=f"High cyclomatic complexity in '{sym.name}' ({sym.complexity})",
                    description=(
                        f"{sym.kind.capitalize()} '{sym.name}' has complexity score {sym.complexity} "
                        f"across lines {sym.line_start}-{sym.line_end}."
                    ),
                    category="code_review",
                    severity=SeverityLevel.MEDIUM if sym.complexity < 18 else SeverityLevel.HIGH,
                    evidence_status=EvidenceStatus.SOURCE_CONFIRMED,
                    file_path=sym.file_path,
                    line_start=sym.line_start,
                    line_end=sym.line_end,
                    recommendation="Decompose conditional branches into smaller single-purpose helpers.",
                )
            )
    return findings
