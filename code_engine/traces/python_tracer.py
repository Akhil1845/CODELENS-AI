"""Real Python sys.settrace harness for sandboxed line-by-line execution visualization."""

from __future__ import annotations

import ast
import collections
import io
import json
import sys
import traceback
from contextlib import redirect_stderr, redirect_stdout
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


TRACE_MARKER = "__CODELENS_TRACE_JSON__"


def _classify_and_serialize(value: Any, *, depth: int = 0) -> dict[str, Any]:
    """Serialize a Python runtime value with data-structure visualization metadata."""
    if depth > 3:
        return {"kind": "object", "type": type(value).__name__, "repr": repr(value)[:80]}

    if value is None or isinstance(value, (bool, int, float)):
        return {"kind": "scalar", "type": type(value).__name__, "value": value}
    if isinstance(value, str):
        return {"kind": "scalar", "type": "str", "value": value[:200]}
    if isinstance(value, collections.deque):
        items = [_classify_and_serialize(v, depth=depth + 1) for v in list(value)[:50]]
        return {"kind": "stack_or_queue", "type": "deque", "length": len(value), "items": items}
    if isinstance(value, (list, tuple)):
        is_matrix = bool(value) and all(isinstance(row, (list, tuple)) for row in value[:20])
        kind = "matrix" if is_matrix else "array"
        items = [_classify_and_serialize(v, depth=depth + 1) for v in list(value)[:50]]
        return {"kind": kind, "type": type(value).__name__, "length": len(value), "items": items}
    if isinstance(value, dict):
        entries = {
            str(k)[:60]: _classify_and_serialize(v, depth=depth + 1)
            for k, v in list(value.items())[:50]
        }
        return {"kind": "hashmap", "type": "dict", "length": len(value), "entries": entries}
    if isinstance(value, (set, frozenset)):
        items = [_classify_and_serialize(v, depth=depth + 1) for v in list(value)[:50]]
        return {"kind": "set", "type": type(value).__name__, "length": len(value), "items": items}
    return {"kind": "object", "type": type(value).__name__, "repr": repr(value)[:120]}


def _extract_line_constructs(source: str) -> dict[int, list[str]]:
    """Map 1-based line numbers to AST control-flow constructs (loop, conditional, call, return)."""
    constructs: dict[int, set[str]] = collections.defaultdict(set)
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return {}
    for node in ast.walk(tree):
        lineno = getattr(node, "lineno", None)
        if lineno is None:
            continue
        if isinstance(node, (ast.For, ast.AsyncFor, ast.While)):
            constructs[lineno].add("loop")
        elif isinstance(node, (ast.If, ast.IfExp)):
            constructs[lineno].add("conditional")
        elif isinstance(node, ast.Call):
            constructs[lineno].add("call")
        elif isinstance(node, ast.Return):
            constructs[lineno].add("return")
    return {k: sorted(v) for k, v in constructs.items()}


def trace_python_source(
    source: str, *, filename: str = "<user_code>", max_steps: int = 500
) -> dict[str, Any]:
    """Execute Python source under sys.settrace and capture real line-by-line frames and locals."""
    line_constructs = _extract_line_constructs(source)
    steps: list[dict[str, Any]] = []
    call_stack: list[dict[str, Any]] = []
    stdout_buf = io.StringIO()
    stderr_buf = io.StringIO()
    last_stdout_pos = 0
    last_stderr_pos = 0
    exit_code = 0
    error_message: str | None = None
    truncated = False

    def _snapshot_locals(frame: Any) -> dict[str, Any]:
        return {
            k: _classify_and_serialize(v)
            for k, v in frame.f_locals.items()
            if not k.startswith("__") and not callable(v)
        }

    def tracer(frame: Any, event: str, arg: Any) -> Any:
        nonlocal last_stdout_pos, last_stderr_pos, truncated
        if frame.f_code.co_filename != filename:
            return None
        if len(steps) >= max_steps:
            truncated = True
            return None
        if event not in {"call", "line", "return", "exception"}:
            return tracer

        func_name = frame.f_code.co_name
        lineno = frame.f_lineno
        locals_snap = _snapshot_locals(frame)

        if event == "call":
            call_stack.append({"function": func_name, "line": lineno, "locals": locals_snap})
        elif event == "line" and call_stack:
            call_stack[-1] = {"function": func_name, "line": lineno, "locals": locals_snap}

        cur_out = stdout_buf.getvalue()
        cur_err = stderr_buf.getvalue()
        stdout_delta = cur_out[last_stdout_pos:]
        stderr_delta = cur_err[last_stderr_pos:]
        last_stdout_pos = len(cur_out)
        last_stderr_pos = len(cur_err)

        step_entry: dict[str, Any] = {
            "step": len(steps) + 1,
            "event": event,
            "line": lineno,
            "function": func_name,
            "locals": locals_snap,
            "call_stack": [dict(f) for f in call_stack],
            "constructs": line_constructs.get(lineno, []),
            "stdout_delta": stdout_delta,
            "stderr_delta": stderr_delta,
        }
        if event == "return":
            step_entry["return_value"] = _classify_and_serialize(arg)
            if call_stack:
                call_stack.pop()
        elif event == "exception" and isinstance(arg, tuple) and len(arg) >= 2:
            step_entry["exception"] = f"{arg[0].__name__}: {arg[1]}"

        steps.append(step_entry)
        return tracer

    try:
        compiled = compile(source, filename, "exec")
    except SyntaxError as exc:
        return {
            "exit_code": 1,
            "stdout": "",
            "stderr": f"SyntaxError: {exc.msg} (line {exc.lineno})",
            "steps": [],
            "truncated": False,
            "error_message": f"SyntaxError: {exc.msg} (line {exc.lineno})",
        }

    exec_globals: dict[str, Any] = {"__name__": "__main__", "__file__": filename}
    old_trace = sys.gettrace()
    try:
        with redirect_stdout(stdout_buf), redirect_stderr(stderr_buf):
            sys.settrace(tracer)
            try:
                exec(compiled, exec_globals)  # noqa: S102
            except Exception:
                exit_code = 1
                error_message = traceback.format_exc()
                stderr_buf.write(error_message)
            finally:
                sys.settrace(old_trace)
    finally:
        sys.settrace(old_trace)

    return {
        "exit_code": exit_code,
        "stdout": stdout_buf.getvalue(),
        "stderr": stderr_buf.getvalue(),
        "steps": steps,
        "truncated": truncated,
        "error_message": error_message,
    }


def build_container_trace_runner(target_path: str, *, max_steps: int = 500) -> str:
    """Return a self-contained Python script to run inside Docker and emit TRACE_MARKER JSON."""
    return f"""import ast, collections, io, json, sys, traceback
from contextlib import redirect_stdout, redirect_stderr

TARGET = {target_path!r}
MAX_STEPS = {max_steps}
MARKER = {TRACE_MARKER!r}

def _ser(val, depth=0):
    if depth > 3:
        return {{"kind": "object", "type": type(val).__name__, "repr": repr(val)[:80]}}
    if val is None or isinstance(val, (bool, int, float)):
        return {{"kind": "scalar", "type": type(val).__name__, "value": val}}
    if isinstance(val, str):
        return {{"kind": "scalar", "type": "str", "value": val[:200]}}
    if isinstance(val, collections.deque):
        return {{"kind": "stack_or_queue", "type": "deque", "length": len(val), "items": [_ser(v, depth+1) for v in list(val)[:50]]}}
    if isinstance(val, (list, tuple)):
        is_mat = bool(val) and all(isinstance(r, (list, tuple)) for r in val[:20])
        return {{"kind": "matrix" if is_mat else "array", "type": type(val).__name__, "length": len(val), "items": [_ser(v, depth+1) for v in list(val)[:50]]}}
    if isinstance(val, dict):
        return {{"kind": "hashmap", "type": "dict", "length": len(val), "entries": {{str(k)[:60]: _ser(v, depth+1) for k, v in list(val.items())[:50]}}}}
    if isinstance(val, (set, frozenset)):
        return {{"kind": "set", "type": type(val).__name__, "length": len(val), "items": [_ser(v, depth+1) for v in list(val)[:50]]}}
    return {{"kind": "object", "type": type(val).__name__, "repr": repr(val)[:120]}}

src = open(TARGET, "r", encoding="utf-8", errors="replace").read()
constructs = collections.defaultdict(set)
try:
    tree = ast.parse(src)
    for n in ast.walk(tree):
        ln = getattr(n, "lineno", None)
        if ln is None: continue
        if isinstance(n, (ast.For, ast.AsyncFor, ast.While)): constructs[ln].add("loop")
        elif isinstance(n, (ast.If, ast.IfExp)): constructs[ln].add("conditional")
        elif isinstance(n, ast.Call): constructs[ln].add("call")
        elif isinstance(n, ast.Return): constructs[ln].add("return")
except SyntaxError:
    pass
constructs = {{k: sorted(v) for k, v in constructs.items()}}

steps, call_stack = [], []
out_buf, err_buf = io.StringIO(), io.StringIO()
last_o, last_e = 0, 0
exit_code = 0

def _snap(frame):
    return {{k: _ser(v) for k, v in frame.f_locals.items() if not k.startswith("__") and not callable(v)}}

def tracer(frame, event, arg):
    global last_o, last_e
    if frame.f_code.co_filename != TARGET or len(steps) >= MAX_STEPS:
        return None
    if event not in ("call", "line", "return", "exception"):
        return tracer
    fn, ln = frame.f_code.co_name, frame.f_lineno
    loc = _snap(frame)
    if event == "call":
        call_stack.append({{"function": fn, "line": ln, "locals": loc}})
    elif event == "line" and call_stack:
        call_stack[-1] = {{"function": fn, "line": ln, "locals": loc}}
    co, ce = out_buf.getvalue(), err_buf.getvalue()
    entry = {{
        "step": len(steps) + 1, "event": event, "line": ln, "function": fn,
        "locals": loc, "call_stack": [dict(f) for f in call_stack],
        "constructs": constructs.get(ln, []),
        "stdout_delta": co[last_o:], "stderr_delta": ce[last_e:],
    }}
    last_o, last_e = len(co), len(ce)
    if event == "return":
        entry["return_value"] = _ser(arg)
        if call_stack: call_stack.pop()
    elif event == "exception" and isinstance(arg, tuple) and len(arg) >= 2:
        entry["exception"] = f"{{arg[0].__name__}}: {{arg[1]}}"
    steps.append(entry)
    return tracer

try:
    code_obj = compile(src, TARGET, "exec")
    with redirect_stdout(out_buf), redirect_stderr(err_buf):
        sys.settrace(tracer)
        try:
            exec(code_obj, {{"__name__": "__main__", "__file__": TARGET}})
        except Exception:
            exit_code = 1
            err_buf.write(traceback.format_exc())
        finally:
            sys.settrace(None)
except SyntaxError as exc:
    exit_code = 1
    err_buf.write(f"SyntaxError: {{exc.msg}} (line {{exc.lineno}})")

payload = {{"exit_code": exit_code, "stdout": out_buf.getvalue(), "stderr": err_buf.getvalue(), "steps": steps}}
print(MARKER + json.dumps(payload))
sys.exit(exit_code)
"""
