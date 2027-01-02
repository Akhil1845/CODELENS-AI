"""Multi-language stack trace parser and expected-vs-actual output comparator."""

from __future__ import annotations

import difflib
import re
from typing import Any

_PY_FRAME_RE = re.compile(r'^\s*File "([^"]+)", line (\d+), in (.+)$')
_PY_EXC_RE = re.compile(
    r"^([A-Za-z_][A-Za-z0-9_.]*(?:Error|Exception|Warning|Exit|Interrupt)):\s*(.*)$"
)
_NODE_FRAME_RE = re.compile(r"^\s*at\s+(?:(.+?)\s+\()?([^():]+):(\d+):(\d+)\)?$")
_JAVA_FRAME_RE = re.compile(r"^\s*at\s+([A-Za-z0-9_.$]+)\(([^:()]+):(\d+)\)$")
_CPP_GDB_RE = re.compile(r"^#\d+\s+(?:0x[0-9a-fA-F]+\s+in\s+)?(.+?)\s*\(.*?\)\s+at\s+([^:]+):(\d+)$")
_CPP_DIAG_RE = re.compile(r"^([^:\s][^:]*):(\d+):(?:\d+:)?\s*(?:fatal\s+)?error:\s*(.+)$")


def parse_stack_trace(traceback_text: str) -> dict[str, Any]:
    """Parse Python, Node.js, Java, and C/C++ tracebacks without fabricating frames."""
    frames: list[dict[str, Any]] = []
    exception_type: str | None = None
    exception_message: str | None = None
    language = "unknown"

    lines = traceback_text.splitlines()
    for i, line in enumerate(lines):
        if py_m := _PY_FRAME_RE.match(line):
            language = "python"
            code_line = lines[i + 1].strip() if i + 1 < len(lines) else ""
            frames.append(
                {
                    "file": py_m.group(1),
                    "line": int(py_m.group(2)),
                    "function": py_m.group(3).strip(),
                    "code": code_line,
                }
            )
            continue

        if java_m := _JAVA_FRAME_RE.match(line):
            language = "java"
            frames.append(
                {
                    "file": java_m.group(2),
                    "line": int(java_m.group(3)),
                    "function": java_m.group(1).strip(),
                    "code": "",
                }
            )
            continue

        if node_m := _NODE_FRAME_RE.match(line):
            if language == "unknown":
                language = "javascript"
            frames.append(
                {
                    "file": node_m.group(2).strip(),
                    "line": int(node_m.group(3)),
                    "column": int(node_m.group(4)),
                    "function": (node_m.group(1) or "<anonymous>").strip(),
                    "code": "",
                }
            )
            continue

        if gdb_m := _CPP_GDB_RE.match(line.strip()):
            language = "cpp"
            frames.append(
                {
                    "file": gdb_m.group(2).strip(),
                    "line": int(gdb_m.group(3)),
                    "function": gdb_m.group(1).strip(),
                    "code": "",
                }
            )
            continue

        if cpp_m := _CPP_DIAG_RE.match(line.strip()):
            language = "cpp"
            exception_type = "CompileError"
            exception_message = cpp_m.group(3).strip()
            frames.append(
                {
                    "file": cpp_m.group(1).strip(),
                    "line": int(cpp_m.group(2)),
                    "function": "<compile>",
                    "code": "",
                }
            )
            continue

        exc_match = _PY_EXC_RE.match(line.strip())
        if exc_match:
            exception_type = exc_match.group(1)
            exception_message = exc_match.group(2)

    failing_frame = frames[-1] if language == "python" and frames else (frames[0] if frames else None)
    return {
        "language": language,
        "exception_type": exception_type,
        "exception_message": exception_message,
        "frames": frames,
        "failing_frame": failing_frame,
    }


def compare_expected_actual(
    expected_output: str | None, actual_output: str | None
) -> dict[str, Any]:
    """Compare expected vs actual output and return an exact unified diff."""
    if expected_output is None or actual_output is None:
        return {"compared": False, "matches": None, "diff": ""}

    matches = expected_output == actual_output
    diff_lines = list(
        difflib.unified_diff(
            expected_output.splitlines(keepends=True),
            actual_output.splitlines(keepends=True),
            fromfile="expected",
            tofile="actual",
        )
    )
    return {
        "compared": True,
        "matches": matches,
        "diff": "".join(diff_lines),
    }
