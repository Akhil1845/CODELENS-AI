"""Python AST symbol, call graph, import, dead-code, and complexity extractor."""

from __future__ import annotations

import ast
import math
from dataclasses import dataclass, field
from typing import Any

from shared.schemas import CodeSymbol


@dataclass
class AstFileResult:
    symbols: list[CodeSymbol]
    syntax_error: str | None = None
    bare_except_lines: list[int] | None = None
    imports: list[dict[str, Any]] = field(default_factory=list)
    calls: list[dict[str, Any]] = field(default_factory=list)
    dead_code: list[dict[str, Any]] = field(default_factory=list)
    loc: int = 0
    comment_lines: int = 0
    maintainability_index: float = 100.0


def _compute_complexity(node: ast.AST) -> int:
    complexity = 1
    for child in ast.walk(node):
        if isinstance(
            child,
            (
                ast.If,
                ast.For,
                ast.AsyncFor,
                ast.While,
                ast.ExceptHandler,
                ast.With,
                ast.AsyncWith,
                ast.IfExp,
                ast.comprehension,
            ),
        ):
            complexity += 1
        elif isinstance(child, ast.BoolOp):
            complexity += max(1, len(child.values) - 1)
    return complexity


def _callee_name(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        prefix = _callee_name(node.value)
        return f"{prefix}.{node.attr}" if prefix else node.attr
    return None


def _compute_maintainability_index(
    loc: int, total_complexity: int, symbol_count: int, comment_lines: int
) -> float:
    """Compute a deterministic Maintainability Index (0-100) from LOC, complexity, and comments."""
    if loc <= 0:
        return 100.0
    avg_cc = total_complexity / max(1, symbol_count)
    # SEI-inspired bounded index: penalizes high LOC and cyclomatic complexity, rewards comments
    raw = 171.0 - 5.2 * math.log(max(1, loc * 4)) - 0.23 * avg_cc - 16.2 * math.log(max(1, loc))
    normalized = (raw * 100.0) / 171.0
    comment_bonus = min(8.0, (comment_lines / max(1, loc)) * 20.0)
    return round(max(0.0, min(100.0, normalized + comment_bonus)), 2)


def _find_unreachable_in_stmts(
    stmts: list[ast.stmt], file_path: str, scope_name: str, out: list[dict[str, Any]]
) -> None:
    """Detect statements that appear after a terminal statement in the same block."""
    terminal_hit: str | None = None
    for stmt in stmts:
        if terminal_hit is not None:
            out.append(
                {
                    "file_path": file_path,
                    "line_start": stmt.lineno,
                    "line_end": getattr(stmt, "end_lineno", stmt.lineno) or stmt.lineno,
                    "symbol": scope_name,
                    "reason": f"Unreachable statement after '{terminal_hit}' in '{scope_name}'.",
                }
            )
            break

        if isinstance(stmt, ast.Return):
            terminal_hit = "return"
        elif isinstance(stmt, ast.Raise):
            terminal_hit = "raise"
        elif isinstance(stmt, ast.Break):
            terminal_hit = "break"
        elif isinstance(stmt, ast.Continue):
            terminal_hit = "continue"
        elif isinstance(stmt, ast.If):
            if isinstance(stmt.test, ast.Constant) and stmt.test.value is False and stmt.body:
                first = stmt.body[0]
                last = stmt.body[-1]
                out.append(
                    {
                        "file_path": file_path,
                        "line_start": first.lineno,
                        "line_end": getattr(last, "end_lineno", last.lineno) or last.lineno,
                        "symbol": scope_name,
                        "reason": "Unreachable 'if False:' branch.",
                    }
                )
            _find_unreachable_in_stmts(stmt.body, file_path, scope_name, out)
            _find_unreachable_in_stmts(stmt.orelse, file_path, scope_name, out)
        elif isinstance(stmt, (ast.For, ast.AsyncFor, ast.While)):
            _find_unreachable_in_stmts(stmt.body, file_path, scope_name, out)
            _find_unreachable_in_stmts(stmt.orelse, file_path, scope_name, out)
        elif isinstance(stmt, ast.Try):
            _find_unreachable_in_stmts(stmt.body, file_path, scope_name, out)
            for handler in stmt.handlers:
                _find_unreachable_in_stmts(handler.body, file_path, scope_name, out)
            _find_unreachable_in_stmts(stmt.orelse, file_path, scope_name, out)
            _find_unreachable_in_stmts(stmt.finalbody, file_path, scope_name, out)
        elif isinstance(stmt, (ast.With, ast.AsyncWith)):
            _find_unreachable_in_stmts(stmt.body, file_path, scope_name, out)


def _collect_calls(
    node: ast.AST, file_path: str, caller: str, calls: list[dict[str, Any]]
) -> None:
    """Collect function/method call edges within a scope without descending into nested defs."""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        if isinstance(child, ast.Call):
            callee = _callee_name(child.func)
            if callee:
                calls.append(
                    {
                        "caller": caller,
                        "callee": callee,
                        "file_path": file_path,
                        "line": child.lineno,
                    }
                )
        _collect_calls(child, file_path, caller, calls)


def parse_python_ast(file_path: str, source: str) -> AstFileResult:
    """Parse a Python source file and extract symbols, imports, calls, dead code, and complexity."""
    lines = source.splitlines()
    loc = sum(1 for ln in lines if ln.strip() and not ln.lstrip().startswith("#"))
    comment_lines = sum(1 for ln in lines if ln.lstrip().startswith("#"))

    try:
        tree = ast.parse(source, filename=file_path)
    except SyntaxError as exc:
        return AstFileResult(
            symbols=[],
            syntax_error=f"Line {exc.lineno}: {exc.msg}",
            bare_except_lines=[],
            loc=loc,
            comment_lines=comment_lines,
            maintainability_index=0.0,
        )

    symbols: list[CodeSymbol] = []
    bare_excepts: list[int] = []
    imports: list[dict[str, Any]] = []
    calls: list[dict[str, Any]] = []
    dead_code: list[dict[str, Any]] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler) and node.type is None:
            bare_excepts.append(node.lineno)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                imports.append(
                    {
                        "file_path": file_path,
                        "line": node.lineno,
                        "module": alias.name,
                        "names": [alias.name],
                        "alias": alias.asname,
                        "is_relative": False,
                        "level": 0,
                    }
                )
        elif isinstance(node, ast.ImportFrom):
            imports.append(
                {
                    "file_path": file_path,
                    "line": node.lineno,
                    "module": node.module or "",
                    "names": [a.name for a in node.names],
                    "alias": None,
                    "is_relative": node.level > 0,
                    "level": node.level,
                }
            )

    _collect_calls(tree, file_path, "<module>", calls)
    _find_unreachable_in_stmts(tree.body, file_path, "<module>", dead_code)

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            symbols.append(
                CodeSymbol(
                    name=node.name,
                    kind="function",
                    file_path=file_path,
                    line_start=node.lineno,
                    line_end=node.end_lineno or node.lineno,
                    complexity=_compute_complexity(node),
                    docstring=ast.get_docstring(node),
                )
            )
            _collect_calls(node, file_path, node.name, calls)
            _find_unreachable_in_stmts(node.body, file_path, node.name, dead_code)
        elif isinstance(node, ast.ClassDef):
            symbols.append(
                CodeSymbol(
                    name=node.name,
                    kind="class",
                    file_path=file_path,
                    line_start=node.lineno,
                    line_end=node.end_lineno or node.lineno,
                    complexity=_compute_complexity(node),
                    docstring=ast.get_docstring(node),
                )
            )
            for member in node.body:
                if isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    qname = f"{node.name}.{member.name}"
                    symbols.append(
                        CodeSymbol(
                            name=qname,
                            kind="method",
                            file_path=file_path,
                            line_start=member.lineno,
                            line_end=member.end_lineno or member.lineno,
                            complexity=_compute_complexity(member),
                            docstring=ast.get_docstring(member),
                        )
                    )
                    _collect_calls(member, file_path, qname, calls)
                    _find_unreachable_in_stmts(member.body, file_path, qname, dead_code)

    total_cc = sum(s.complexity for s in symbols)
    mi = _compute_maintainability_index(loc, total_cc, len(symbols), comment_lines)

    return AstFileResult(
        symbols=symbols,
        bare_except_lines=bare_excepts,
        imports=imports,
        calls=calls,
        dead_code=dead_code,
        loc=loc,
        comment_lines=comment_lines,
        maintainability_index=mi,
    )
