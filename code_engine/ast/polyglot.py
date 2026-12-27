"""Polyglot symbol & complexity parser for TypeScript/JavaScript, Java, and C/C++."""

from __future__ import annotations

import re

from shared.schemas import CodeSymbol

_EXTENSION_LANGUAGE = {
    ".js": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".java": "java",
    ".c": "c",
    ".h": "c",
    ".cpp": "cpp",
    ".cc": "cpp",
    ".hpp": "cpp",
}

_JS_TS_FUNC = re.compile(
    r"^\s*(?:export\s+)?(?:async\s+)?function\s+([A-Za-z_$][\w$]*)\s*\("
)
_JS_TS_ARROW = re.compile(
    r"^\s*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s+)?\([^)]*\)\s*=>"
)
_CLASS_DECL = re.compile(
    r"^\s*(?:export\s+|public\s+|private\s+|protected\s+|abstract\s+|final\s+)*class\s+([A-Za-z_]\w*)"
)
_JAVA_METHOD = re.compile(
    r"^\s*(?:public|private|protected|static|final|synchronized|\s)+[\w<>\[\]]+\s+([A-Za-z_]\w*)\s*\([^;]*\)\s*\{"
)
_C_FUNC = re.compile(
    r"^\s*(?:static\s+|inline\s+|const\s+)*(?:void|int|long|double|float|char|bool|size_t|auto|std::\w+)\s+([A-Za-z_]\w*)\s*\([^;]*\)\s*\{"
)
_BRANCH_TOKENS = re.compile(r"\b(if|else\s+if|for|while|case|catch|\?\s*:|&&|\|\|)\b")


def is_supported_polyglot_file(suffix: str) -> bool:
    return suffix.lower() in _EXTENSION_LANGUAGE


def parse_polyglot_symbols(rel_path: str, source: str, suffix: str) -> list[CodeSymbol]:
    """Extract functions, classes, methods, and approximate cyclomatic complexity."""
    lang = _EXTENSION_LANGUAGE.get(suffix.lower())
    if not lang:
        return []

    lines = source.splitlines()
    symbols: list[CodeSymbol] = []
    total = len(lines)

    for idx, line in enumerate(lines, start=1):
        name: str | None = None
        kind = "function"

        if class_m := _CLASS_DECL.match(line):
            name = class_m.group(1)
            kind = "class"
        elif lang in {"javascript", "typescript"}:
            if fn_m := (_JS_TS_FUNC.match(line) or _JS_TS_ARROW.match(line)):
                name = fn_m.group(1)
        elif lang == "java":
            if m_m := _JAVA_METHOD.match(line):
                candidate = m_m.group(1)
                if candidate not in {"if", "for", "while", "switch", "catch"}:
                    name = candidate
                    kind = "method"
        elif lang in {"c", "cpp"}:
            if c_m := _C_FUNC.match(line):
                candidate = c_m.group(1)
                if candidate not in {"if", "for", "while", "switch", "catch"}:
                    name = candidate

        if not name:
            continue

        # Estimate block span via brace depth up to 120 lines
        end_line = idx
        brace_depth = line.count("{") - line.count("}")
        cursor = idx
        while brace_depth > 0 and cursor < min(total, idx + 120):
            cursor += 1
            nxt = lines[cursor - 1]
            brace_depth += nxt.count("{") - nxt.count("}")
            end_line = cursor

        block_text = "\n".join(lines[idx - 1 : end_line])
        complexity = 1 + len(_BRANCH_TOKENS.findall(block_text))
        symbols.append(
            CodeSymbol(
                name=name,
                kind=kind,
                file_path=rel_path,
                line_start=idx,
                line_end=end_line,
                complexity=complexity,
            )
        )

    return symbols
