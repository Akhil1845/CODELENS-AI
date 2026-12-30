"""Language-aware structural AST parsing for TypeScript/JavaScript, Java, and C/C++."""

from __future__ import annotations

import math
import re
from typing import Any

from code_engine.ast.python_ast import AstFileResult
from shared.schemas import CodeSymbol

_CONTROL_KEYWORDS = frozenset(
    {
        "if",
        "else",
        "for",
        "while",
        "switch",
        "case",
        "catch",
        "return",
        "throw",
        "sizeof",
        "typeof",
        "delete",
        "new",
        "await",
        "yield",
    }
)

_JS_TS_IMPORT_RE = re.compile(
    r"""^\s*import\s+(?:[\s\S]*?\s+from\s+)?['"]([^'"]+)['"]""",
)
_JS_REQUIRE_RE = re.compile(r"""require\s*\(\s*['"]([^'"]+)['"]\s*\)""")
_JAVA_IMPORT_RE = re.compile(r"^\s*import\s+(?:static\s+)?([A-Za-z0-9_.*]+)\s*;")
_CPP_INCLUDE_RE = re.compile(r'^\s*#\s*include\s+[<"]([^>"]+)[>"]')

_JS_CLASS_RE = re.compile(
    r"^\s*(?:export\s+)?(?:default\s+)?(?:abstract\s+)?(?:class|interface)\s+([A-Za-z_$][A-Za-z0-9_$]*)"
)
_JS_FUNC_RE = re.compile(
    r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s*\*?\s*([A-Za-z_$][A-Za-z0-9_$]*)\s*\("
)
_JS_ARROW_RE = re.compile(
    r"^\s*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*=\s*(?:async\s+)?(?:\([^)]*\)|[A-Za-z_$][A-Za-z0-9_$]*)\s*(?::[^=]+)?=>"
)
_JS_METHOD_RE = re.compile(
    r"^\s*(?:public|private|protected|static|async|readonly|\s)*([A-Za-z_$][A-Za-z0-9_$]*)\s*\([^;]*\)\s*(?::[^{]+)?\{"
)

_JAVA_CLASS_RE = re.compile(
    r"^\s*(?:public|private|protected|abstract|final|static|\s)*(?:class|interface|enum|record)\s+([A-Za-z_][A-Za-z0-9_]*)"
)
_JAVA_METHOD_RE = re.compile(
    r"^\s*(?:public|private|protected|static|final|synchronized|abstract|native|\s)+(?:<[^>]+>\s+)?[A-Za-z_][A-Za-z0-9_<>\[\],\s]*\s+([A-Za-z_][A-Za-z0-9_]*)\s*\([^;]*\)\s*(?:throws\s+[^{]+)?\{"
)

_CPP_CLASS_RE = re.compile(
    r"^\s*(?:template\s*<[^>]+>\s*)?(?:class|struct|enum\s+class|enum)\s+([A-Za-z_][A-Za-z0-9_]*)"
)
_CPP_FUNC_RE = re.compile(
    r"^\s*(?:inline|static|virtual|explicit|constexpr|extern|\s)*(?:[A-Za-z_][A-Za-z0-9_:<>*&\s]+)\s+([A-Za-z_~][A-Za-z0-9_:~]*)\s*\([^;]*\)\s*(?:const|noexcept|override|final|\s)*\{"
)

_CALL_RE = re.compile(r"\b([A-Za-z_$][A-Za-z0-9_$.]*)\s*\(")
_COMPLEXITY_TOKEN_RE = re.compile(r"\b(?:if|else\s+if|for|while|case|catch)\b|&&|\|\||\?")
_TERMINAL_STMT_RE = re.compile(r"^\s*(return\b|throw\b|break\s*;|continue\s*;)")


def strip_comments_and_strings(source: str) -> tuple[str, int]:
    """Replace string literals and comments with spaces while preserving line structure."""
    out: list[str] = []
    comment_lines = 0
    i = 0
    n = len(source)
    in_line_comment = False
    in_block_comment = False
    in_string: str | None = None
    line_had_comment = False

    while i < n:
        ch = source[i]
        nxt = source[i + 1] if i + 1 < n else ""

        if in_line_comment:
            if ch == "\n":
                in_line_comment = False
                if line_had_comment:
                    comment_lines += 1
                    line_had_comment = False
                out.append("\n")
            else:
                out.append(" ")
            i += 1
            continue

        if in_block_comment:
            if ch == "*" and nxt == "/":
                in_block_comment = False
                out.extend((" ", " "))
                i += 2
                continue
            if ch == "\n":
                comment_lines += 1
                out.append("\n")
            else:
                out.append(" ")
            i += 1
            continue

        if in_string is not None:
            if ch == "\\" and i + 1 < n:
                out.extend((" ", " "))
                i += 2
                continue
            if ch == in_string:
                in_string = None
            out.append("\n" if ch == "\n" else " ")
            i += 1
            continue

        if ch == "/" and nxt == "/":
            in_line_comment = True
            line_had_comment = True
            out.extend((" ", " "))
            i += 2
            continue
        if ch == "/" and nxt == "*":
            in_block_comment = True
            line_had_comment = True
            out.extend((" ", " "))
            i += 2
            continue
        if ch in ('"', "'", "`"):
            in_string = ch
            out.append(" ")
            i += 1
            continue

        out.append(ch)
        i += 1

    if line_had_comment:
        comment_lines += 1
    return "".join(out), comment_lines


def _find_block_end(lines: list[str], start_idx: int) -> int:
    """Find 1-based closing line of a brace-delimited block starting at 0-based start_idx."""
    depth = 0
    seen_open = False
    for idx in range(start_idx, len(lines)):
        line = lines[idx]
        for ch in line:
            if ch == "{":
                depth += 1
                seen_open = True
            elif ch == "}":
                depth -= 1
                if seen_open and depth <= 0:
                    return idx + 1
    return start_idx + 1


def _complexity_in_span(lines: list[str], start_line: int, end_line: int) -> int:
    snippet = "\n".join(lines[start_line - 1 : end_line])
    return 1 + len(_COMPLEXITY_TOKEN_RE.findall(snippet))


def _compute_mi(loc: int, total_complexity: int, symbol_count: int, comment_lines: int) -> float:
    if loc <= 0:
        return 100.0
    avg_cc = total_complexity / max(1, symbol_count)
    raw = 171.0 - 5.2 * math.log(max(1, loc * 4)) - 0.23 * avg_cc - 16.2 * math.log(max(1, loc))
    normalized = (raw * 100.0) / 171.0
    comment_bonus = min(8.0, (comment_lines / max(1, loc)) * 20.0)
    return round(max(0.0, min(100.0, normalized + comment_bonus)), 2)


def parse_multilang_ast(file_path: str, source: str, language: str) -> AstFileResult:
    """Parse JS/TS, Java, or C/C++ source files for symbols, imports, calls, dead code, and MI."""
    raw_lines = source.splitlines()
    sanitized, comment_lines = strip_comments_and_strings(source)
    san_lines = sanitized.splitlines()
    loc = sum(1 for ln in san_lines if ln.strip())

    symbols: list[CodeSymbol] = []
    imports: list[dict[str, Any]] = []
    calls: list[dict[str, Any]] = []
    dead_code: list[dict[str, Any]] = []

    # 1. Extract imports from raw lines (preserving quoted module names)
    for idx, raw_line in enumerate(raw_lines, start=1):
        if language in {"javascript", "typescript"}:
            m = _JS_TS_IMPORT_RE.match(raw_line)
            if m:
                imports.append(
                    {
                        "file_path": file_path,
                        "line": idx,
                        "module": m.group(1),
                        "names": [m.group(1)],
                        "is_relative": m.group(1).startswith("."),
                    }
                )
            for req in _JS_REQUIRE_RE.finditer(raw_line):
                mod = req.group(1)
                imports.append(
                    {
                        "file_path": file_path,
                        "line": idx,
                        "module": mod,
                        "names": [mod],
                        "is_relative": mod.startswith("."),
                    }
                )
        elif language == "java":
            m = _JAVA_IMPORT_RE.match(raw_line)
            if m:
                imports.append(
                    {
                        "file_path": file_path,
                        "line": idx,
                        "module": m.group(1),
                        "names": [m.group(1).split(".")[-1]],
                        "is_relative": False,
                    }
                )
        elif language in {"c", "cpp"}:
            m = _CPP_INCLUDE_RE.match(raw_line)
            if m:
                imports.append(
                    {
                        "file_path": file_path,
                        "line": idx,
                        "module": m.group(1),
                        "names": [m.group(1)],
                        "is_relative": '"' in raw_line,
                    }
                )

    # 2. Extract symbols (classes, interfaces, structs, functions, methods) using sanitized lines
    class_stack: list[tuple[str, int]] = []  # (class_name, end_line)
    for idx, line in enumerate(san_lines):
        line_no = idx + 1
        while class_stack and line_no > class_stack[-1][1]:
            class_stack.pop()

        stripped = line.strip()
        if not stripped:
            continue

        matched_symbol = False
        if language in {"javascript", "typescript"}:
            cm = _JS_CLASS_RE.match(line)
            if cm:
                name = cm.group(1)
                end_line = _find_block_end(san_lines, idx)
                symbols.append(
                    CodeSymbol(
                        name=name,
                        kind="class",
                        file_path=file_path,
                        line_start=line_no,
                        line_end=end_line,
                        complexity=_complexity_in_span(san_lines, line_no, end_line),
                    )
                )
                class_stack.append((name, end_line))
                matched_symbol = True
            elif fm := _JS_FUNC_RE.match(line):
                name = fm.group(1)
                end_line = _find_block_end(san_lines, idx)
                symbols.append(
                    CodeSymbol(
                        name=name,
                        kind="function",
                        file_path=file_path,
                        line_start=line_no,
                        line_end=end_line,
                        complexity=_complexity_in_span(san_lines, line_no, end_line),
                    )
                )
                matched_symbol = True
            elif am := _JS_ARROW_RE.match(line):
                name = am.group(1)
                end_line = _find_block_end(san_lines, idx) if "{" in line else line_no
                symbols.append(
                    CodeSymbol(
                        name=name,
                        kind="function",
                        file_path=file_path,
                        line_start=line_no,
                        line_end=end_line,
                        complexity=_complexity_in_span(san_lines, line_no, end_line),
                    )
                )
                matched_symbol = True
            elif class_stack and (mm := _JS_METHOD_RE.match(line)):
                mname = mm.group(1)
                if mname not in _CONTROL_KEYWORDS:
                    end_line = _find_block_end(san_lines, idx)
                    symbols.append(
                        CodeSymbol(
                            name=f"{class_stack[-1][0]}.{mname}",
                            kind="method",
                            file_path=file_path,
                            line_start=line_no,
                            line_end=end_line,
                            complexity=_complexity_in_span(san_lines, line_no, end_line),
                        )
                    )
                    matched_symbol = True

        elif language == "java":
            if cm := _JAVA_CLASS_RE.match(line):
                name = cm.group(1)
                end_line = _find_block_end(san_lines, idx)
                symbols.append(
                    CodeSymbol(
                        name=name,
                        kind="class",
                        file_path=file_path,
                        line_start=line_no,
                        line_end=end_line,
                        complexity=_complexity_in_span(san_lines, line_no, end_line),
                    )
                )
                class_stack.append((name, end_line))
                matched_symbol = True
            elif mm := _JAVA_METHOD_RE.match(line):
                mname = mm.group(1)
                if mname not in _CONTROL_KEYWORDS:
                    end_line = _find_block_end(san_lines, idx)
                    qname = f"{class_stack[-1][0]}.{mname}" if class_stack else mname
                    symbols.append(
                        CodeSymbol(
                            name=qname,
                            kind="method" if class_stack else "function",
                            file_path=file_path,
                            line_start=line_no,
                            line_end=end_line,
                            complexity=_complexity_in_span(san_lines, line_no, end_line),
                        )
                    )
                    matched_symbol = True

        elif language in {"c", "cpp"}:
            if cm := _CPP_CLASS_RE.match(line):
                name = cm.group(1)
                end_line = _find_block_end(san_lines, idx)
                symbols.append(
                    CodeSymbol(
                        name=name,
                        kind="class",
                        file_path=file_path,
                        line_start=line_no,
                        line_end=end_line,
                        complexity=_complexity_in_span(san_lines, line_no, end_line),
                    )
                )
                class_stack.append((name, end_line))
                matched_symbol = True
            elif fm := _CPP_FUNC_RE.match(line):
                fname = fm.group(1)
                if fname not in _CONTROL_KEYWORDS:
                    end_line = _find_block_end(san_lines, idx)
                    qname = f"{class_stack[-1][0]}.{fname}" if class_stack else fname
                    symbols.append(
                        CodeSymbol(
                            name=qname,
                            kind="method" if class_stack else "function",
                            file_path=file_path,
                            line_start=line_no,
                            line_end=end_line,
                            complexity=_complexity_in_span(san_lines, line_no, end_line),
                        )
                    )
                    matched_symbol = True

        # 3. Extract call expressions on non-declaration lines
        if not matched_symbol:
            caller = "<module>"
            for sym in symbols:
                if sym.kind in {"function", "method"} and sym.line_start <= line_no <= sym.line_end:
                    caller = sym.name
            for call_m in _CALL_RE.finditer(line):
                callee = call_m.group(1)
                if callee not in _CONTROL_KEYWORDS and callee != caller.split(".")[-1]:
                    calls.append(
                        {
                            "caller": caller,
                            "callee": callee,
                            "file_path": file_path,
                            "line": line_no,
                        }
                    )

    # 4. Detect unreachable code after terminal statements at the same brace depth
    brace_depth = 0
    terminal_at_depth: dict[int, str] = {}
    for idx, line in enumerate(san_lines):
        line_no = idx + 1
        stripped = line.strip()
        if not stripped:
            continue

        # Closing brace exits current scope
        if stripped.startswith("}"):
            terminal_at_depth.pop(brace_depth, None)
            brace_depth = max(0, brace_depth - stripped.count("}"))
            continue

        if brace_depth in terminal_at_depth and not stripped.startswith(("case ", "default:", "}")):
            term = terminal_at_depth.pop(brace_depth)
            dead_code.append(
                {
                    "file_path": file_path,
                    "line_start": line_no,
                    "line_end": line_no,
                    "symbol": "<block>",
                    "reason": f"Unreachable statement after '{term}'.",
                }
            )

        if (tm := _TERMINAL_STMT_RE.match(stripped)) and "{" not in stripped and "}" not in stripped:
            terminal_at_depth[brace_depth] = tm.group(1).rstrip(";")

        brace_depth += line.count("{") - line.count("}")
        brace_depth = max(0, brace_depth)

    total_cc = sum(s.complexity for s in symbols)
    mi = _compute_mi(loc, total_cc, len(symbols), comment_lines)

    return AstFileResult(
        symbols=symbols,
        imports=imports,
        calls=calls,
        dead_code=dead_code,
        loc=loc,
        comment_lines=comment_lines,
        maintainability_index=mi,
    )
