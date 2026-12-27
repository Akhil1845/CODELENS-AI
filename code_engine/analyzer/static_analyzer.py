"""Static code analyzer detecting complexity hotspots, syntax errors, and duplicated blocks."""

from __future__ import annotations

import hashlib
from collections import defaultdict
from pathlib import Path

from code_engine.ast.polyglot import is_supported_polyglot_file, parse_polyglot_symbols
from code_engine.ast.python_ast import parse_python_ast
from code_engine.code_review.reviewer import review_symbols_and_ast
from code_engine.refactoring.suggester import build_refactoring_suggestions
from shared.constants import IGNORED_DIRECTORIES
from shared.enums import EvidenceStatus, SeverityLevel
from shared.schemas import CodeAnalysisReport, CodeSymbol, EvidenceItem, Finding


def detect_duplicate_blocks(
    files: list[tuple[str, str]], *, window_lines: int = 6
) -> list[Finding]:
    """Detect exact repeated multi-line non-trivial code blocks across files."""
    seen: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for rel_path, content in files:
        lines = [line.strip() for line in content.splitlines()]
        if len(lines) < window_lines:
            continue
        for i in range(0, len(lines) - window_lines + 1):
            block = lines[i : i + window_lines]
            if sum(1 for ln in block if ln and not ln.startswith("#")) < window_lines - 1:
                continue
            joined = "\n".join(block)
            if len(joined) < 80:
                continue
            digest = hashlib.sha256(joined.encode("utf-8")).hexdigest()[:16]
            seen[digest].append((rel_path, i + 1))

    findings: list[Finding] = []
    for digest, locations in seen.items():
        if len(locations) > 1:
            first_path, first_line = locations[0]
            findings.append(
                Finding(
                    id=f"dup:{digest}",
                    title="Duplicate code block detected",
                    description=f"Identical {window_lines}-line block appears in {len(locations)} locations.",
                    category="duplicate_code",
                    severity=SeverityLevel.LOW,
                    evidence_status=EvidenceStatus.SOURCE_CONFIRMED,
                    file_path=first_path,
                    line_start=first_line,
                    line_end=first_line + window_lines - 1,
                    recommendation="Extract repeated block into a shared helper function.",
                    evidence=[
                        EvidenceItem(
                            source=f"{p}:{ln}",
                            file_path=p,
                            line_start=ln,
                            line_end=ln + window_lines - 1,
                            status=EvidenceStatus.SOURCE_CONFIRMED,
                            confidence=0.95,
                            collector="duplicate_block_detector",
                        )
                        for p, ln in locations[:4]
                    ],
                )
            )
    return findings


def analyze_workspace_code(project_id: str, project_path: Path | str) -> CodeAnalysisReport:
    """Perform static AST, complexity, review, refactoring, and duplication analysis."""
    root = Path(project_path).resolve()
    if not root.exists():
        return CodeAnalysisReport(
            project_id=project_id,
            status=EvidenceStatus.NOT_DETECTED,
            errors=[f"Workspace path '{root}' does not exist."],
        )

    py_files: list[tuple[str, str]] = []
    all_symbols: list[CodeSymbol] = []
    findings: list[Finding] = []
    errors: list[str] = []

    for item in sorted(root.rglob("*")):
        if not item.is_file() or item.is_symlink():
            continue
        if any(part in IGNORED_DIRECTORIES for part in item.parts):
            continue
        suffix = item.suffix.lower()
        if suffix != ".py" and not is_supported_polyglot_file(suffix):
            continue
        rel = item.relative_to(root).as_posix()
        text = item.read_text(encoding="utf-8", errors="replace")
        py_files.append((rel, text))

        if suffix != ".py":
            all_symbols.extend(parse_polyglot_symbols(rel, text, suffix))
            continue

        ast_res = parse_python_ast(rel, text)
        if ast_res.syntax_error:
            findings.append(
                Finding(
                    id=f"syntax:{rel}",
                    title=f"Python syntax error in {rel}",
                    description=ast_res.syntax_error,
                    category="syntax_error",
                    severity=SeverityLevel.HIGH,
                    evidence_status=EvidenceStatus.SOURCE_CONFIRMED,
                    file_path=rel,
                    recommendation="Fix Python syntax error before running tests or execution.",
                )
            )
        for line_no in ast_res.bare_except_lines or []:
            findings.append(
                Finding(
                    id=f"bare_except:{rel}:{line_no}",
                    title="Bare except clause catches BaseException",
                    description=f"Bare 'except:' found at {rel}:{line_no}.",
                    category="code_quality",
                    severity=SeverityLevel.MEDIUM,
                    evidence_status=EvidenceStatus.SOURCE_CONFIRMED,
                    file_path=rel,
                    line_start=line_no,
                    line_end=line_no,
                    recommendation="Catch explicit exception subclasses (e.g., 'except ValueError:').",
                )
            )
        all_symbols.extend(ast_res.symbols)

    findings.extend(review_symbols_and_ast(all_symbols))
    findings.extend(build_refactoring_suggestions(all_symbols))
    findings.extend(detect_duplicate_blocks(py_files))

    complexities = [s.complexity for s in all_symbols]
    avg_c = round(sum(complexities) / len(complexities), 2) if complexities else 0.0
    max_c = max(complexities) if complexities else 0

    return CodeAnalysisReport(
        project_id=project_id,
        files_analyzed=len(py_files),
        symbols=all_symbols,
        findings=findings,
        average_complexity=avg_c,
        max_complexity=max_c,
        status=EvidenceStatus.SOURCE_CONFIRMED if py_files else EvidenceStatus.NOT_DETECTED,
        errors=errors,
    )
