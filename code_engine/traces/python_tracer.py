"""Real Python sys.settrace harness for sandboxed line-by-line execution visualization."""

from __future__ import annotations

import json
from typing import Any

_HARNESS_TEMPLATE = '''import io
import json
import sys

_TARGET_CODE = {code_literal}
_MAX_STEPS = {max_steps}
_steps = []
_stdout_buf = io.StringIO()
_orig_stdout = sys.stdout
sys.stdout = _stdout_buf

def _safe_repr(val, depth=0):
    if depth > 2:
        return repr(val)[:80]
    if val is None or isinstance(val, (bool, int, float)):
        return val
    if isinstance(val, str):
        return val[:120]
    if isinstance(val, (list, tuple)):
        return [_safe_repr(item, depth + 1) for item in val[:25]]
    if isinstance(val, dict):
        return {{str(k)[:40]: _safe_repr(v, depth + 1) for k, v in list(val.items())[:25]}}
    return repr(val)[:120]

def _tracer(frame, event, arg):
    if frame.f_code.co_filename != "<sandbox_target>":
        return _tracer
    if event not in ("line", "call", "return", "exception"):
        return _tracer
    if len(_steps) >= _MAX_STEPS:
        return None
    local_vars = {{
        k: _safe_repr(v)
        for k, v in frame.f_locals.items()
        if not k.startswith("__") and not callable(v)
    }}
    depth = 0
    cur = frame
    while cur is not None:
        if cur.f_code.co_filename == "<sandbox_target>":
            depth += 1
        cur = cur.f_back
    _steps.append({{
        "step": len(_steps) + 1,
        "event": event,
        "line": frame.f_lineno,
        "function": frame.f_code.co_name,
        "depth": depth,
        "locals": local_vars,
        "stdout": _stdout_buf.getvalue()[-400:],
    }})
    return _tracer

_error = None
try:
    compiled = compile(_TARGET_CODE, "<sandbox_target>", "exec")
    sys.settrace(_tracer)
    exec(compiled, {{"__name__": "__main__"}})
except Exception as exc:
    _error = f"{{type(exc).__name__}}: {{exc}}"
finally:
    sys.settrace(None)
    sys.stdout = _orig_stdout

print(json.dumps({{
    "steps": _steps,
    "stdout": _stdout_buf.getvalue(),
    "error": _error,
}}))
'''


def build_trace_harness(code: str, *, max_steps: int = 200) -> str:
    """Build a self-contained sys.settrace script for execution inside a Docker sandbox."""
    return _HARNESS_TEMPLATE.format(
        code_literal=json.dumps(code),
        max_steps=max(1, min(max_steps, 500)),
    )


def parse_trace_output(stdout: str) -> dict[str, Any]:
    """Parse JSON trace output emitted by the sandboxed tracer harness."""
    text = stdout.strip()
    if not text:
        return {"steps": [], "stdout": "", "error": None}
    last_line = text.splitlines()[-1]
    try:
        data = json.loads(last_line)
        if isinstance(data, dict) and isinstance(data.get("steps"), list):
            return {
                "steps": data["steps"],
                "stdout": str(data.get("stdout", "")),
                "error": data.get("error"),
            }
    except json.JSONDecodeError:
        pass
    return {"steps": [], "stdout": stdout, "error": None}
