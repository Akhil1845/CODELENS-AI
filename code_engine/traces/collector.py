"""Execution trace collection helpers storing genuine stdout/stderr/frame payloads."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from code_engine.traces.python_tracer import TRACE_MARKER


@dataclass(frozen=True)
class ExecutionTrace:
    project_id: str
    command: str
    exit_code: int
    stdout: str
    stderr: str
    duration_seconds: float
    steps: list[dict[str, Any]] = field(default_factory=list)


def extract_trace_payload(raw_stdout: str) -> tuple[str, list[dict[str, Any]], int | None]:
    """Separate user stdout from an embedded TRACE_MARKER JSON payload."""
    idx = raw_stdout.rfind(TRACE_MARKER)
    if idx == -1:
        return raw_stdout, [], None
    prefix = raw_stdout[:idx]
    json_str = raw_stdout[idx + len(TRACE_MARKER) :].strip()
    try:
        parsed = json.loads(json_str)
        user_stdout = parsed.get("stdout", prefix)
        steps = list(parsed.get("steps", []))
        exit_code = parsed.get("exit_code")
        return str(user_stdout), steps, exit_code
    except json.JSONDecodeError:
        return raw_stdout, [], None
