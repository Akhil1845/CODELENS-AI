"""Live registry tests verifying allowlists, routing, and secret redaction for MCP tools."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from agent_engine.mcp.models import McpServerConfig, McpToolDeniedError
from agent_engine.mcp.registry import McpToolRegistry

FIXTURE = str(Path(__file__).parent / "fixtures" / "stdio_mcp_server.py")


async def test_mcp_registry_allowlist_and_secret_redaction() -> None:
    registry = McpToolRegistry(
        [
            McpServerConfig(
                name="fixture",
                transport="stdio",
                command=[sys.executable, FIXTURE],
                allowed_tools=["echo"],
                timeout_seconds=5.0,
            )
        ]
    )
    tools = await registry.discover_tools("fixture")
    assert [t.name for t in tools] == ["echo"]

    with pytest.raises(McpToolDeniedError, match="not allowlisted"):
        await registry.call_tool("fixture", "add", {"a": 1, "b": 2})

    fake_token = "sk-" + "a1B2c3D4e5F6g7H8i9J0k1L2"
    res = await registry.call_tool("fixture", "echo", {"text": f"token={fake_token}"})
    assert res.ok is True
    assert fake_token not in res.content[0]["text"]
    assert "REDACTED" in res.content[0]["text"]
