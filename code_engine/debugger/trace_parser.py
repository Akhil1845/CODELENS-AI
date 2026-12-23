"""Stack trace parser extracting genuine Python frame and exception details."""

from __future__ import annotations

import re
from typing import Any

_FRAME_RE = re.compile(r'^\s*File "([^"]+)", line (\d+), in (.+)$')
_EXC_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_.]*(?:Error|Exception|Warning|Exit|Interrupt)):\s*(.*)$")


def parse_stack_trace(traceback_text: str) -> dict[str, Any]:
    """Parse Python tracebacks without fabricating frames or root causes."""
    frames: list[dict[str, Any]] = []
    exception_type: str | None = None
    exception_message: str | None = None

    lines = traceback_text.splitlines()
    for i, line in enumerate(lines):
        frame_match = _FRAME_RE.match(line)
        if frame_match:
            code_line = lines[i + 1].strip() if i + 1 < len(lines) else ""
            frames.append(
                {
                    "file": frame_match.group(1),
                    "line": int(frame_match.group(2)),
                    "function": frame_match.group(3).strip(),
                    "code": code_line,
                }
            )
            continue
        exc_match = _EXC_RE.match(line.strip())
        if exc_match:
            exception_type = exc_match.group(1)
            exception_message = exc_match.group(2)

    return {
        "exception_type": exception_type,
        "exception_message": exception_message,
        "frames": frames,
    }
