"""Real GDB batch-mode execution tracer for C and C++ inside Docker."""

from __future__ import annotations

import re
from typing import Any

from code_engine.traces.python_tracer import TRACE_MARKER

_GDB_LOC_RE = re.compile(r"^(?:Breakpoint\s+\d+,\s+)?([A-Za-z_~][A-Za-z0-9_:~]*)\s*\(.*?\)\s+at\s+([^:]+):(\d+)")
_GDB_LOCAL_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.+)$")


def build_gdb_container_command(source_path: str, *, is_cpp: bool, max_steps: int = 200) -> str:
    """Build a shell command compiling with -g and stepping under gdb if available."""
    compiler = "g++ -g -O0 -std=c++17" if is_cpp else "gcc -g -O0"
    step_cmds = " ".join(
        ['-ex "step" -ex "frame" -ex "info locals"'] * min(max_steps, 50)
    )
    return (
        f"{compiler} {source_path} -o /tmp/a.out && "
        "if command -v gdb >/dev/null 2>&1; then "
        f'gdb -q -batch -ex "set pagination off" -ex "break main" -ex "run" {step_cmds} /tmp/a.out; '
        "else /tmp/a.out; fi"
    )


def parse_gdb_trace_output(raw_output: str, target_filename: str) -> tuple[str, list[dict[str, Any]]]:
    """Parse real GDB batch output into structured execution trace steps."""
    steps: list[dict[str, Any]] = []
    user_lines: list[str] = []
    current_func: str | None = None
    current_line: int | None = None
    current_locals: dict[str, Any] = {}

    def _flush_step() -> None:
        if current_func is not None and current_line is not None:
            steps.append(
                {
                    "step": len(steps) + 1,
                    "event": "line",
                    "line": current_line,
                    "function": current_func,
                    "locals": dict(current_locals),
                    "call_stack": [{"function": current_func, "line": current_line}],
                    "stdout_delta": "",
                    "stderr_delta": "",
                }
            )

    for line in raw_output.splitlines():
        if TRACE_MARKER in line:
            continue
        loc_m = _GDB_LOC_RE.match(line.strip())
        if loc_m and target_filename in loc_m.group(2):
            _flush_step()
            current_func = loc_m.group(1)
            current_line = int(loc_m.group(3))
            current_locals = {}
            continue
        if current_func is not None:
            local_m = _GDB_LOCAL_RE.match(line.strip())
            if local_m:
                name, val = local_m.group(1), local_m.group(2).strip()
                current_locals[name] = {"kind": "scalar", "type": "c/cpp", "value": val[:120]}
                continue
        if not line.startswith(("Breakpoint ", "Starting program:", "No locals.", "[Inferior ")):
            user_lines.append(line)

    _flush_step()
    return "\n".join(user_lines), steps
