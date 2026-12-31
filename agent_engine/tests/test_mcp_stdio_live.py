"""Live subprocess tests for StdioMcpClient against a real stdio JSON-RPC 2.0 MCP server."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from agent_engine.mcp.models import McpServerConfig, McpTransportError
from agent_engine.mcp.stdio_client import StdioMcpClient

FIXTURE = str(Path(__file__).parent / "fixtures" / "stdio_mcp_server.py")


async def test_live_stdio_mcp_handshake_list_and_call() -> None:
    cfg = McpServerConfig(
        name="fixture",
        transport="stdio",
        command=[sys.executable, FIXTURE],
        timeout_seconds=5.0,
    )
    async with StdioMcpClient(cfg) as client:
        tools = await client.list_tools()
        names = {t.name for t in tools}
        assert {"echo", "add", "fail", "sleep"} <= names

        echo = await client.call_tool("echo", {"text": "hello mcp"})
        assert echo.ok is True
        assert echo.content[0]["text"] == "hello mcp"

        added = await client.call_tool("add", {"a": 19, "b": 23})
        assert added.ok is True
        assert added.structured_content == {"sum": 42.0}

        failed = await client.call_tool("fail")
        assert failed.ok is False
        assert failed.is_error is True
        assert "simulated tool failure" in (failed.error or "")


async def test_live_stdio_mcp_timeout() -> None:
    cfg = McpServerConfig(
        name="fixture_slow",
        transport="stdio",
        command=[sys.executable, FIXTURE],
        timeout_seconds=0.3,
    )
    async with StdioMcpClient(cfg) as client:
        with pytest.raises(McpTransportError, match="timed out"):
            await client.call_tool("sleep", {"seconds": 2.0})
