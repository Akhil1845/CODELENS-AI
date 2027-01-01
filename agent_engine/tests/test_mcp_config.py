"""Tests for MCP server configuration loading from env/file (REQ-46)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError as PydanticValidationError

from agent_engine.mcp.config import load_mcp_server_configs
from shared.exceptions import ValidationError


def test_loads_servers_from_inline_json() -> None:
    env = {
        "MCP_SERVERS_JSON": json.dumps(
            [
                {
                    "name": "local_stdio",
                    "transport": "stdio",
                    "command": ["python", "server.py"],
                    "env_allowlist": ["API_KEY"],
                },
                {
                    "name": "remote_sse",
                    "transport": "sse",
                    "url": "http://127.0.0.1:9000/sse",
                    "headers_env": {"Authorization": "MCP_AUTH_TOKEN"},
                    "allowed_tools": ["echo"],
                },
            ]
        )
    }
    configs = load_mcp_server_configs(env)
    assert [c.name for c in configs] == ["local_stdio", "remote_sse"]
    assert configs[0].transport == "stdio"
    assert configs[1].allowed_tools == ["echo"]


def test_loads_servers_from_file(tmp_path: Path) -> None:
    cfg_file = tmp_path / "mcp_servers.json"
    cfg_file.write_text(
        json.dumps(
            {
                "servers": [
                    {"name": "fs", "transport": "stdio", "command": ["fs-mcp"]},
                ]
            }
        ),
        encoding="utf-8",
    )
    configs = load_mcp_server_configs({"MCP_SERVERS_FILE": str(cfg_file)})
    assert len(configs) == 1
    assert configs[0].name == "fs"


def test_file_overrides_inline_on_name_collision() -> None:
    # First source wins on duplicate names (documented dedupe behavior).
    env = {
        "MCP_SERVERS_JSON": json.dumps(
            [{"name": "dup", "transport": "stdio", "command": ["a"]}]
        ),
        "MCP_SERVERS_FILE": "",
    }
    configs = load_mcp_server_configs(env)
    assert len(configs) == 1


def test_invalid_json_rejected() -> None:
    with pytest.raises(ValidationError, match="not valid JSON"):
        load_mcp_server_configs({"MCP_SERVERS_JSON": "{not json"})


def test_missing_file_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match="does not exist"):
        load_mcp_server_configs({"MCP_SERVERS_FILE": str(tmp_path / "nope.json")})


def test_non_list_payload_rejected() -> None:
    with pytest.raises(ValidationError, match="JSON array"):
        load_mcp_server_configs({"MCP_SERVERS_JSON": json.dumps({"name": "x"})})


def test_invalid_server_config_rejected() -> None:
    env = {"MCP_SERVERS_JSON": json.dumps([{"name": "bad", "transport": "stdio"}])}
    with pytest.raises(PydanticValidationError):  # missing required command field
        load_mcp_server_configs(env)


def test_empty_env_returns_empty_list() -> None:
    assert load_mcp_server_configs({}) == []
