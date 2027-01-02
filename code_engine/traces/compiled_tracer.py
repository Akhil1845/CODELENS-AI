"""Source-instrumented step-by-step trace harnesses for Java, C, and C++."""

from __future__ import annotations

import re
from typing import Any

_TRACE_MARKER = "__CL_TRACE__|"
_C_FUNC_RE = re.compile(
    r"^\s*(?:static\s+|inline\s+)?(?:void|int|long|double|float|char|bool|std::\w+|\w+)\s+([A-Za-z_]\w*)\s*\([^;]*\)\s*\{"
)
_JAVA_FUNC_RE = re.compile(
    r"^\s*(?:public|private|protected|static|\s)+[\w<>\[\]]+\s+([A-Za-z_]\w*)\s*\([^;]*\)\s*\{"
)


def _is_instrumentable_line(stripped: str) -> bool:
    if not stripped:
        return False
    if stripped.startswith(("//", "/*", "*", "*/", "#", "import ", "package ", "using ")):
        return False
    if stripped in {"{", "}", "};", "else {", "try {", "finally {"}:
        return False
    if stripped.startswith(("class ", "struct ", "public class ", "interface ", "enum ", "namespace ")):
        return False
    if not stripped.endswith(";") and not stripped.endswith("{"):
        return False
    if stripped.startswith(("if ", "if(", "for ", "for(", "while ", "while(", "switch ", "case ", "default:")):
        return False
    return True


def build_c_or_cpp_trace_harness(code: str, *, cpp: bool = False, max_steps: int = 200) -> str:
    """Instrument C or C++ code to emit line/function trace markers to stderr."""
    lines = code.splitlines()
    out: list[str] = []
    if "#include <stdio.h>" not in code and "#include <cstdio>" not in code:
        out.append("#include <stdio.h>" if not cpp else "#include <cstdio>")
    out.append(
        "static int _cl_trace_count = 0;\n"
        f"static void _cl_step(int ln, const char* fn) {{ "
        f"if (_cl_trace_count < {max(1, min(max_steps, 500))}) {{ "
        f"_cl_trace_count++; "
        f"fprintf(stderr, \"{_TRACE_MARKER}%d|%s\\n\", ln, fn); }} }}"
    )
    current_func = "<global>"
    brace_depth = 0
    for idx, line in enumerate(lines, start=1):
        stripped = line.strip()
        m = _C_FUNC_RE.match(line)
        if m:
            current_func = m.group(1)
        if brace_depth > 0 and _is_instrumentable_line(stripped) and not stripped.startswith("return "):
            out.append(f'_cl_step({idx}, "{current_func}"); {line}')
        elif brace_depth > 0 and stripped.startswith("return "):
            indent = line[: len(line) - len(line.lstrip())]
            out.append(f'{indent}_cl_step({idx}, "{current_func}");')
            out.append(line)
        else:
            out.append(line)
        brace_depth += line.count("{") - line.count("}")
        if brace_depth <= 0:
            brace_depth = 0
            current_func = "<global>"
    return "\n".join(out) + "\n"


def build_java_trace_harness(code: str, *, max_steps: int = 200) -> str:
    """Instrument Java code to emit line/method trace markers to stderr."""
    lines = code.splitlines()
    out: list[str] = []
    current_func = "<class>"
    brace_depth = 0
    helper_injected = False
    for idx, line in enumerate(lines, start=1):
        stripped = line.strip()
        m = _JAVA_FUNC_RE.match(line)
        if m:
            current_func = m.group(1)
        if brace_depth >= 2 and _is_instrumentable_line(stripped) and not stripped.startswith("return "):
            out.append(f'_clStep({idx}, "{current_func}"); {line}')
        elif brace_depth >= 2 and stripped.startswith("return "):
            indent = line[: len(line) - len(line.lstrip())]
            out.append(f'{indent}_clStep({idx}, "{current_func}");')
            out.append(line)
        else:
            out.append(line)
        brace_depth += line.count("{") - line.count("}")
        if not helper_injected and "class " in line and "{" in line:
            helper_injected = True
            out.append(
                "    private static int _clCount = 0;\n"
                f"    private static void _clStep(int ln, String fn) {{ "
                f"if (_clCount < {max(1, min(max_steps, 500))}) {{ "
                f"_clCount++; System.err.println(\"{_TRACE_MARKER}\" + ln + \"|\" + fn); }} }}"
            )
    return "\n".join(out) + "\n"


def parse_compiled_trace_stderr(stderr: str) -> tuple[list[dict[str, Any]], str]:
    """Extract structured trace steps and remaining non-trace stderr."""
    steps: list[dict[str, Any]] = []
    clean_err: list[str] = []
    for raw in stderr.splitlines():
        if raw.startswith(_TRACE_MARKER):
            parts = raw[len(_TRACE_MARKER) :].split("|", 1)
            if len(parts) == 2 and parts[0].isdigit():
                steps.append(
                    {
                        "step": len(steps) + 1,
                        "event": "line",
                        "line": int(parts[0]),
                        "function": parts[1],
                        "depth": 1,
                        "locals": {},
                        "stdout": "",
                    }
                )
                continue
        clean_err.append(raw)
    return steps, "\n".join(clean_err).strip()
