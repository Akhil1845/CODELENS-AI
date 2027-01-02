"""Static code analyzer for Python, JS/TS, Java, and C/C++ with call graphs, cycles, dead code, and MI."""

from __future__ import annotations

import hashlib
from collections import defaultdict
from pathlib import Path
from typing import Any

from code_engine.ast.multi_lang_ast import parse_multilang_ast
from code_engine.ast.python_ast import AstFileResult, parse_python_ast
from code_engine.code_review.reviewer import review_symbols_and_ast
from code_engine.refactoring.suggester import build_refactoring_suggestions
from shared.constants import IGNORED_DIRECTORIES
from shared.enums import EvidenceStatus, SeverityLevel
from shared.schemas import CodeAnalysisReport, CodeSymbol, EvidenceItem, Finding

_SUPPORTED_ANALYZER_EXTENSIONS: dict[str, str] = {
    ".py": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".java": "java",
    ".c": "c",
    ".h": "c",
    ".cpp": "cpp",
    ".hpp": "cpp",
    ".cc": "cpp",
    ".cxx": "cpp",
}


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
            non_trivial = sum(
                1 for ln in block if ln and not ln.startswith(("#", "//", "/*", "*"))
            )
            if non_trivial < window_lines - 1:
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


def _resolve_internal_import(
    source_file: str, imp: dict[str, Any], known_files: set[str]
) -> str | None:
    """Resolve an import entry to a relative file path inside the project if internal."""
    module = str(imp.get("module", "") or "")
    if not module:
        return None

    source_dir = Path(source_file).parent
    ext = Path(source_file).suffix.lower()

    if ext == ".py":
        if imp.get("is_relative"):
            level = int(imp.get("level", 1))
            base = source_dir
            for _ in range(max(0, level - 1)):
                base = base.parent
            rel_mod = module.replace(".", "/")
            candidates = [
                (base / f"{rel_mod}.py").as_posix().lstrip("./"),
                (base / rel_mod / "__init__.py").as_posix().lstrip("./"),
            ]
        else:
            rel_mod = module.replace(".", "/")
            candidates = [
                f"{rel_mod}.py",
                f"{rel_mod}/__init__.py",
            ]
        for cand in candidates:
            if cand in known_files:
                return cand
        return None

    if ext in {".js", ".jsx", ".ts", ".tsx"} and module.startswith("."):
        base_target = (source_dir / module).as_posix()
        # Normalize '..' segments
        parts: list[str] = []
        for part in base_target.split("/"):
            if part in {"", "."}:
                continue
            if part == "..":
                if parts:
                    parts.pop()
            else:
                parts.append(part)
        norm = "/".join(parts)
        for suffix in ("", ".ts", ".tsx", ".js", ".jsx", "/index.ts", "/index.js"):
            cand = f"{norm}{suffix}"
            if cand in known_files:
                return cand
        return None

    if ext in {".c", ".h", ".cpp", ".hpp", ".cc", ".cxx"} and imp.get("is_relative"):
        cand = (source_dir / module).as_posix().lstrip("./")
        if cand in known_files:
            return cand
        for kf in known_files:
            if kf.endswith(f"/{module}") or kf == module:
                return kf
    return None


def detect_circular_dependencies(
    imports_by_file: dict[str, list[dict[str, Any]]], known_files: set[str]
) -> tuple[list[list[str]], list[Finding]]:
    """Detect circular import cycles across project files using DFS."""
    adj: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for src, imps in imports_by_file.items():
        for imp in imps:
            target = _resolve_internal_import(src, imp, known_files)
            if target and target != src:
                adj[src].append((target, int(imp.get("line", 1))))

    state: dict[str, int] = {}  # 0=unvisited, 1=visiting, 2=visited
    stack: list[str] = []
    edge_lines: dict[tuple[str, str], int] = {}
    seen_cycles: set[tuple[str, ...]] = set()
    cycles: list[list[str]] = []
    findings: list[Finding] = []

    def dfs(node: str) -> None:
        state[node] = 1
        stack.append(node)
        for nxt, line_no in adj.get(node, []):
            edge_lines[(node, nxt)] = line_no
            nxt_state = state.get(nxt, 0)
            if nxt_state == 0:
                dfs(nxt)
            elif nxt_state == 1 and nxt in stack:
                idx = stack.index(nxt)
                cycle = [*stack[idx:], nxt]
                # Canonicalize cycle rotation for deduplication
                core = cycle[:-1]
                min_idx = core.index(min(core))
                canon = tuple(core[min_idx:] + core[:min_idx])
                if canon not in seen_cycles:
                    seen_cycles.add(canon)
                    cycles.append(cycle)
                    first_edge_line = edge_lines.get((cycle[0], cycle[1]), 1)
                    findings.append(
                        Finding(
                            id=f"cycle:{':'.join(canon)}",
                            title=f"Circular dependency detected ({' -> '.join(cycle)})",
                            description=f"Cyclic import chain across {len(core)} files: {' -> '.join(cycle)}.",
                            category="circular_dependency",
                            severity=SeverityLevel.MEDIUM,
                            evidence_status=EvidenceStatus.SOURCE_CONFIRMED,
                            file_path=cycle[0],
                            line_start=first_edge_line,
                            line_end=first_edge_line,
                            recommendation="Break the import cycle by extracting shared types/interfaces or inverting the dependency.",
                            evidence=[
                                EvidenceItem(
                                    source=f"{cycle[i]}:{edge_lines.get((cycle[i], cycle[i + 1]), 1)}",
                                    file_path=cycle[i],
                                    line_start=edge_lines.get((cycle[i], cycle[i + 1]), 1),
                                    line_end=edge_lines.get((cycle[i], cycle[i + 1]), 1),
                                    status=EvidenceStatus.SOURCE_CONFIRMED,
                                    confidence=1.0,
                                    collector="dependency_cycle_detector",
                                )
                                for i in range(len(cycle) - 1)
                            ],
                        )
                    )
        stack.pop()
        state[node] = 2

    for node in sorted(known_files):
        if state.get(node, 0) == 0:
            dfs(node)

    return cycles, findings


def analyze_workspace_detailed(project_id: str, project_path: Path | str) -> dict[str, Any]:
    """Perform multi-language AST, call graph, import, cycle, dead-code, duplication, and MI analysis."""
    root = Path(project_path).resolve()
    if not root.exists():
        report = CodeAnalysisReport(
            project_id=project_id,
            status=EvidenceStatus.NOT_DETECTED,
            errors=[f"Workspace path '{root}' does not exist."],
        )
        return {
            "report": report,
            "languages": {},
            "imports": [],
            "call_graph": [],
            "circular_dependencies": [],
            "dead_code": [],
            "maintainability_score": 0.0,
            "file_metrics": [],
        }

    source_files: list[tuple[str, str, str]] = []
    for item in sorted(root.rglob("*")):
        if not item.is_file() or item.is_symlink():
            continue
        if any(part in IGNORED_DIRECTORIES for part in item.parts):
            continue
        lang = _SUPPORTED_ANALYZER_EXTENSIONS.get(item.suffix.lower())
        if not lang:
            continue
        rel = item.relative_to(root).as_posix()
        text = item.read_text(encoding="utf-8", errors="replace")
        source_files.append((rel, lang, text))

    known_files = {rel for rel, _, _ in source_files}
    language_counts: dict[str, int] = defaultdict(int)
    all_symbols: list[CodeSymbol] = []
    all_imports: list[dict[str, Any]] = []
    imports_by_file: dict[str, list[dict[str, Any]]] = {}
    all_calls: list[dict[str, Any]] = []
    all_dead_code: list[dict[str, Any]] = []
    file_metrics: list[dict[str, Any]] = []
    findings: list[Finding] = []
    errors: list[str] = []

    for rel, lang, text in source_files:
        language_counts[lang] += 1
        ast_res: AstFileResult = (
            parse_python_ast(rel, text)
            if lang == "python"
            else parse_multilang_ast(rel, text, lang)
        )

        if ast_res.syntax_error:
            findings.append(
                Finding(
                    id=f"syntax:{rel}",
                    title=f"{lang.capitalize()} syntax error in {rel}",
                    description=ast_res.syntax_error,
                    category="syntax_error",
                    severity=SeverityLevel.HIGH,
                    evidence_status=EvidenceStatus.SOURCE_CONFIRMED,
                    file_path=rel,
                    recommendation="Fix syntax error before running tests or execution.",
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

        for dc in ast_res.dead_code:
            all_dead_code.append(dc)
            findings.append(
                Finding(
                    id=f"dead_code:{dc['file_path']}:{dc['line_start']}",
                    title=f"Unreachable code in {dc['file_path']}:{dc['line_start']}",
                    description=dc["reason"],
                    category="dead_code",
                    severity=SeverityLevel.LOW,
                    evidence_status=EvidenceStatus.SOURCE_CONFIRMED,
                    file_path=dc["file_path"],
                    line_start=dc["line_start"],
                    line_end=dc["line_end"],
                    recommendation="Remove unreachable statements or fix control flow.",
                    evidence=[
                        EvidenceItem(
                            source=f"{dc['file_path']}:{dc['line_start']}",
                            file_path=dc["file_path"],
                            line_start=dc["line_start"],
                            line_end=dc["line_end"],
                            status=EvidenceStatus.SOURCE_CONFIRMED,
                            confidence=1.0,
                            collector=f"{lang}_ast_analyzer",
                        )
                    ],
                )
            )

        all_symbols.extend(ast_res.symbols)
        all_imports.extend(ast_res.imports)
        imports_by_file[rel] = ast_res.imports
        all_calls.extend(ast_res.calls)
        file_metrics.append(
            {
                "file_path": rel,
                "language": lang,
                "loc": ast_res.loc,
                "comment_lines": ast_res.comment_lines,
                "symbol_count": len(ast_res.symbols),
                "maintainability_index": ast_res.maintainability_index,
            }
        )

    cycles, cycle_findings = detect_circular_dependencies(imports_by_file, known_files)
    findings.extend(cycle_findings)
    findings.extend(review_symbols_and_ast(all_symbols))
    findings.extend(build_refactoring_suggestions(all_symbols))
    findings.extend(detect_duplicate_blocks([(rel, text) for rel, _, text in source_files]))

    complexities = [s.complexity for s in all_symbols]
    avg_c = round(sum(complexities) / len(complexities), 2) if complexities else 0.0
    max_c = max(complexities) if complexities else 0
    mi_scores = [m["maintainability_index"] for m in file_metrics]
    overall_mi = round(sum(mi_scores) / len(mi_scores), 2) if mi_scores else 0.0

    report = CodeAnalysisReport(
        project_id=project_id,
        files_analyzed=len(source_files),
        languages=dict(language_counts),
        symbols=all_symbols,
        findings=findings,
        average_complexity=avg_c,
        max_complexity=max_c,
        status=EvidenceStatus.SOURCE_CONFIRMED if source_files else EvidenceStatus.NOT_DETECTED,
        errors=errors,
    )
    return {
        "report": report,
        "languages": dict(language_counts),
        "imports": all_imports,
        "call_graph": all_calls,
        "circular_dependencies": cycles,
        "dead_code": all_dead_code,
        "maintainability_score": overall_mi,
        "file_metrics": file_metrics,
    }


def analyze_workspace_code(project_id: str, project_path: Path | str) -> CodeAnalysisReport:
    """Perform static AST, complexity, review, refactoring, and duplication analysis."""
    return analyze_workspace_detailed(project_id, project_path)["report"]
