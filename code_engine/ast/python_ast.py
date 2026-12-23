"""Python AST symbol and cyclomatic complexity extractor."""

from __future__ import annotations

import ast
from dataclasses import dataclass

from shared.schemas import CodeSymbol


@dataclass
class AstFileResult:
    symbols: list[CodeSymbol]
    syntax_error: str | None = None
    bare_except_lines: list[int] | None = None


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


def parse_python_ast(file_path: str, source: str) -> AstFileResult:
    """Parse a Python source file and extract symbols, complexity, and bare except lines."""
    try:
        tree = ast.parse(source, filename=file_path)
    except SyntaxError as exc:
        return AstFileResult(
            symbols=[],
            syntax_error=f"Line {exc.lineno}: {exc.msg}",
            bare_except_lines=[],
        )

    symbols: list[CodeSymbol] = []
    bare_excepts: list[int] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler) and node.type is None:
            bare_excepts.append(node.lineno)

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
                    symbols.append(
                        CodeSymbol(
                            name=f"{node.name}.{member.name}",
                            kind="method",
                            file_path=file_path,
                            line_start=member.lineno,
                            line_end=member.end_lineno or member.lineno,
                            complexity=_compute_complexity(member),
                            docstring=ast.get_docstring(member),
                        )
                    )

    return AstFileResult(symbols=symbols, bare_except_lines=bare_excepts)
