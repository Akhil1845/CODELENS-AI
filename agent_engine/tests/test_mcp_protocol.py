"""Unit tests for MCP JSON-RPC protocol helpers and server config validation."""

from __future__ import annotations

import pytest

from agent_engine.mcp.models import McpProtocolError, McpServerConfig
from agent_engine.mcp.protocol import (
    build_jsonrpc_request,
    parse_jsonrpc_result,
    parse_tools_list,
)


def test_mcp_server_config_validates_transports_and_env_allowlist(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(ValueError, match="command"):
        McpServerConfig(name="bad_stdio", transport="stdio")
    with pytest.raises(ValueError, match="http"):
        McpServerConfig(name="bad_sse", transport="sse", url="ftp://example.com/sse")

    monkeypatch.setenv("ALLOW_ME", "visible")
    monkeypatch.setenv("HOST_SECRET", "hidden")
    cfg = McpServerConfig(
        name="ok_stdio",
        transport="stdio",
        command=["python"],
        env_allowlist=["ALLOW_ME"],
    )
    env = cfg.build_subprocess_env()
    assert env["ALLOW_ME"] == "visible"
    assert "HOST_SECRET" not in env

    sse_cfg = McpServerConfig(
        name="ok_sse",
        transport="sse",
        url="http://127.0.0.1:9999/sse",
        headers_env={"Authorization": "ALLOW_ME"},
    )
    assert sse_cfg.build_headers() == {"Authorization": "visible"}


def test_jsonrpc_request_and_response_parsing() -> None:
    req = build_jsonrpc_request(1, "tools/list", {"cursor": None})
    assert req == {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {"cursor": None}}

    result = parse_jsonrpc_result({"jsonrpc": "2.0", "id": 1, "result": {"ok": True}}, expected_id=1)
    assert result == {"ok": True}

    with pytest.raises(McpProtocolError, match="mismatch"):
        parse_jsonrpc_result({"jsonrpc": "2.0", "id": 2, "result": {}}, expected_id=1)
    with pytest.raises(McpProtocolError, match="boom"):
        parse_jsonrpc_result(
            {"jsonrpc": "2.0", "id": 1, "error": {"code": -32000, "message": "boom"}},
            expected_id=1,
        )

    tools = parse_tools_list(
        "srv",
        {"tools": [{"name": "echo", "description": "Echo", "inputSchema": {"type": "object"}}]},
    )
    assert len(tools) == 1 and tools[0].server == "srv" and tools[0].name == "echo"
