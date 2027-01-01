"""MCP server management and live tool execution endpoints (REQ-46)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Response

from agent_engine.mcp.registry import get_mcp_registry
from backend.app.schemas.api import McpServerUpsertRequest, McpToolCallRequest

router = APIRouter(prefix="/agents/mcp", tags=["MCP Servers"])


def _registry():
    return get_mcp_registry()


@router.get("/servers", response_model=list[dict])
def list_mcp_servers() -> list[dict]:
    return [s.model_dump(mode="json") for s in _registry().list_servers()]


@router.post("/servers", response_model=dict, status_code=201)
def register_mcp_server(payload: McpServerUpsertRequest) -> dict:
    """Register an MCP server for the lifetime of this process.

    For durable configuration across restarts use ``MCP_SERVERS_JSON`` or
    ``MCP_SERVERS_FILE`` instead.
    """
    _registry().register_server(payload.config)
    return payload.config.model_dump(mode="json")


@router.delete("/servers/{name}", status_code=204)
def unregister_mcp_server(name: str) -> Response:
    _registry().unregister_server(name)
    return Response(status_code=204)


@router.get("/servers/{name}/tools", response_model=list[dict])
async def discover_mcp_tools(name: str) -> list[dict]:
    """Connect to the server and return its advertised (allowlisted) tools."""
    tools = await _registry().discover_tools(name)
    return [t.model_dump(mode="json") for t in tools]


@router.post("/servers/{name}/tools/call", response_model=dict)
async def call_mcp_tool(name: str, payload: McpToolCallRequest) -> dict[str, Any]:
    """Execute a tool on a configured MCP server over stdio or SSE transport."""
    result = await _registry().call_tool(name, payload.tool_name, payload.arguments)
    return result.model_dump(mode="json")
