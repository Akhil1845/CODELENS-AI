"""JSON-RPC 2.0 framing helpers for the Model Context Protocol (MCP)."""

from __future__ import annotations

from typing import Any

from agent_engine.mcp.models import McpProtocolError, McpToolInfo

MCP_PROTOCOL_VERSION = "2024-11-05"


def build_jsonrpc_request(
    request_id: int | str,
    method: str,
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "jsonrpc": "2.0",
        "id": request_id,
        "method": method,
    }
    if params is not None:
        payload["params"] = params
    return payload


def build_jsonrpc_notification(
    method: str,
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
    if params is not None:
        payload["params"] = params
    return payload


def build_initialize_params(client_name: str = "codelens-ai", client_version: str = "0.1.0") -> dict[str, Any]:
    return {
        "protocolVersion": MCP_PROTOCOL_VERSION,
        "capabilities": {},
        "clientInfo": {"name": client_name, "version": client_version},
    }


def parse_jsonrpc_result(message: Any, *, expected_id: int | str | None = None) -> Any:
    """Validate a JSON-RPC 2.0 response and return its ``result`` payload."""
    if not isinstance(message, dict):
        raise McpProtocolError("MCP response must be a JSON object.")
    if expected_id is not None and message.get("id") != expected_id:
        raise McpProtocolError(
            f"MCP response id mismatch: expected {expected_id!r}, got {message.get('id')!r}."
        )
    if "error" in message and message["error"] is not None:
        err = message["error"]
        if isinstance(err, dict):
            code = err.get("code")
            detail = err.get("message") or str(err)
            raise McpProtocolError(f"MCP error ({code}): {detail}")
        raise McpProtocolError(f"MCP error: {err}")
    if "result" not in message:
        raise McpProtocolError("MCP response missing 'result' field.")
    return message["result"]


def parse_tools_list(server_name: str, result: Any) -> list[McpToolInfo]:
    if not isinstance(result, dict):
        raise McpProtocolError("tools/list result must be an object.")
    raw_tools = result.get("tools", [])
    if not isinstance(raw_tools, list):
        raise McpProtocolError("tools/list 'tools' field must be a list.")
    tools: list[McpToolInfo] = []
    for item in raw_tools:
        if not isinstance(item, dict) or not item.get("name"):
            continue
        tools.append(
            McpToolInfo(
                server=server_name,
                name=str(item["name"]),
                description=str(item.get("description") or ""),
                input_schema=dict(item.get("inputSchema") or {}),
            )
        )
    return tools
