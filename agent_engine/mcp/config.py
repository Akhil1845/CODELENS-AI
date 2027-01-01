"""Load MCP server configurations from environment or a JSON config file (REQ-46).

Configuration sources (merged, later sources win on name collision):

- ``MCP_SERVERS_JSON``: inline JSON array of McpServerConfig objects.
- ``MCP_SERVERS_FILE``: path to a JSON file containing an array (or
  ``{"servers": [...]}``) of McpServerConfig objects.

Secrets are never stored in configs: stdio servers receive only allowlisted env
var names and SSE servers resolve header values from named environment variables.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from agent_engine.mcp.models import McpServerConfig
from shared.exceptions import ValidationError


def _coerce_servers(payload: Any, *, source: str) -> list[dict[str, Any]]:
    if isinstance(payload, dict) and isinstance(payload.get("servers"), list):
        payload = payload["servers"]
    if not isinstance(payload, list):
        raise ValidationError(f"MCP server config from {source} must be a JSON array.")
    if not all(isinstance(item, dict) for item in payload):
        raise ValidationError(f"MCP server config from {source} must contain objects.")
    return payload


def load_mcp_server_configs(
    env: dict[str, str] | None = None,
) -> list[McpServerConfig]:
    """Build validated McpServerConfig list from MCP_SERVERS_JSON / MCP_SERVERS_FILE."""
    source_env = env if env is not None else dict(os.environ)
    configs: list[McpServerConfig] = []
    seen: set[str] = set()

    raw_json = source_env.get("MCP_SERVERS_JSON", "").strip()
    if raw_json:
        try:
            payload = json.loads(raw_json)
        except ValueError as exc:
            raise ValidationError(f"MCP_SERVERS_JSON is not valid JSON: {exc}") from exc
        for item in _coerce_servers(payload, source="MCP_SERVERS_JSON"):
            config = McpServerConfig.model_validate(item)
            if config.name in seen:
                continue
            seen.add(config.name)
            configs.append(config)

    raw_file = source_env.get("MCP_SERVERS_FILE", "").strip()
    if raw_file:
        path = Path(raw_file)
        if not path.is_file():
            raise ValidationError(f"MCP_SERVERS_FILE does not exist: {raw_file}")
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise ValidationError(f"MCP server config file {raw_file} is not valid JSON: {exc}") from exc
        for item in _coerce_servers(payload, source=f"file:{raw_file}"):
            config = McpServerConfig.model_validate(item)
            if config.name in seen:
                continue
            seen.add(config.name)
            configs.append(config)

    return configs
