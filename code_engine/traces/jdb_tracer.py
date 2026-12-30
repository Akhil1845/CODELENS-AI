"""Real JDB execution tracer for Java inside Docker."""

from __future__ import annotations

import re
from typing import Any

_JDB_STEP_RE = re.compile(r"Step completed:\s+\"thread=[^\"]+\",\s+([A-Za-z0-9_.$]+)\(\),\s+line=(\d+)")
_JDB_LOCAL_RE = re.compile(r"^\s*([A-Za-z_$][A-Za-z0-9_$]*)\s*=\s*(.+)$")


def build_jdb_container_command(source_path: str, *, max_steps: int = 100) -> str:
    """Build a shell command compiling Java with -g and stepping with jdb if available."""
    steps_script = "\\n".join(["step", "locals"] * min(max_steps, 40) + ["cont"])
    return (
        f"mkdir -p /tmp/build && cp {source_path} /tmp/build/Main.java && "
        "javac -g -d /tmp/build /tmp/build/Main.java && "
        "if command -v jdb >/dev/null 2>&1; then "
        f'printf "stop in Main.main\\nrun\\n{steps_script}\\n" | jdb -classpath /tmp/build Main; '
        "else java -cp /tmp/build Main; fi"
    )


def parse_jdb_trace_output(raw_output: str) -> tuple[str, list[dict[str, Any]]]:
    """Parse real JDB output into structured execution trace steps."""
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
        step_m = _JDB_STEP_RE.search(line)
        if step_m:
            _flush_step()
            current_func = step_m.group(1)
            current_line = int(step_m.group(2))
            current_locals = {}
            continue
        if current_func is not None:
            loc_m = _JDB_LOCAL_RE.match(line)
            if loc_m:
                current_locals[loc_m.group(1)] = {
                    "kind": "scalar",
                    "type": "java",
                    "value": loc_m.group(2).strip()[:120],
                }
                continue
        if not line.startswith(("Initializing jdb", "Deferring breakpoint", "Set deferred", "Method arguments:", "Local variables:", "main[1]")):
            user_lines.append(line)

    _flush_step()
    return "\n".join(user_lines), steps
