"""Safe regex template substitution for custom agent step inputs (no eval / no SSTI)."""

from __future__ import annotations

import re
from typing import Any

_PLACEHOLDER = re.compile(r"\{\{\s*(?P<key>[a-zA-Z0-9_.-]+)\s*\}\}")


def _lookup(path: str, context: dict[str, Any]) -> Any:
    current: Any = context
    for part in path.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        else:
            return None
    return current


def render_template(value: Any, context: dict[str, Any]) -> Any:
    """Recursively substitute ``{{key}}`` placeholders using plain dictionary lookups."""
    if isinstance(value, str):
        def _replace(match: re.Match[str]) -> str:
            found = _lookup(match.group("key"), context)
            return "" if found is None else str(found)

        return _PLACEHOLDER.sub(_replace, value)
    if isinstance(value, list):
        return [render_template(item, context) for item in value]
    if isinstance(value, dict):
        return {k: render_template(v, context) for k, v in value.items()}
    return value
