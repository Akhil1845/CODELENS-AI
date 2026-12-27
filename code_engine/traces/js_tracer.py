"""Line-by-line JavaScript execution tracer for isolated Node.js Docker sandboxes."""

from __future__ import annotations

import json
import re

_VAR_DECL = re.compile(r"^\s*(?:const|let|var)\s+([A-Za-z_$][\w$]*)\b")


def build_js_trace_harness(code: str, *, max_steps: int = 200) -> str:
    """Instrument JavaScript lines to emit step-by-step JSON execution frames."""
    lines = code.splitlines()
    instrumented: list[str] = [
        "const _steps = [];",
        f"const _MAX_STEPS = {max(1, min(max_steps, 500))};",
        "let _stdout = '';",
        "const _origLog = console.log;",
        "console.log = (...args) => { _stdout += args.map(a => typeof a === 'string' ? a : JSON.stringify(a)).join(' ') + '\\n'; };",
        "function _snap(line, fn, vars) {",
        "  if (_steps.length < _MAX_STEPS) {",
        "    _steps.push({ step: _steps.length + 1, event: 'line', line, function: fn, depth: 1, locals: vars, stdout: _stdout.slice(-400) });",
        "  }",
        "}",
        "let _err = null;",
        "try {",
    ]

    tracked_vars: list[str] = []
    for idx, raw in enumerate(lines, start=1):
        stripped = raw.strip()
        if m := _VAR_DECL.match(raw):
            var_name = m.group(1)
            if var_name not in tracked_vars:
                tracked_vars.append(var_name)
        instrumented.append(f"  {raw}")
        if stripped and not stripped.startswith("//") and not stripped.endswith("{") and not stripped.startswith("}"):
            vars_obj = ", ".join(
                f"{v}: (typeof {v} !== 'undefined' ? {v} : undefined)" for v in tracked_vars[:15]
            )
            instrumented.append(f"  _snap({idx}, '<module>', {{ {vars_obj} }});")

    instrumented.extend(
        [
            "} catch (e) {",
            "  _err = `${e.name || 'Error'}: ${e.message || String(e)}`;",
            "}",
            "console.log = _origLog;",
            "process.stdout.write(JSON.stringify({ steps: _steps, stdout: _stdout, error: _err }) + '\\n');",
        ]
    )
    return "\n".join(instrumented)


def is_js_trace_language(language: str) -> bool:
    return language.strip().lower() in {"javascript", "js", "node"}


def format_js_trace_note() -> str:
    return json.dumps({"note": "JavaScript line-level instrumentation active."})
