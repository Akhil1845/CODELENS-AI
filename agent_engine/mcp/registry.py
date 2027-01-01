"""Registry managing configured stdio/SSE MCP servers with allowlist and redaction guards."""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from agent_engine.mcp.models import (
    McpCallResult,
    McpError,
    McpServerConfig,
    McpToolDeniedError,
    McpToolInfo,
)
from agent_engine.mcp.sse_client import SseMcpClient
from agent_engine.mcp.stdio_client import StdioMcpClient
from shared.exceptions import ResourceNotFoundError
from shared.utilities import redact_secrets


def _redact_payload(value: Any) -> Any:
    if isinstance(value, str):
        return redact_secrets(value)
    if isinstance(value, list):
        return [_redact_payload(item) for item in value]
    if isinstance(value, dict):
        return {k: _redact_payload(v) for k, v in value.items()}
    return value


class McpToolRegistry:
    """Stores MCP server configs and executes live tool calls through stdio or SSE clients."""

    def __init__(self, servers: list[McpServerConfig] | None = None) -> None:
        self._servers: dict[str, McpServerConfig] = {s.name: s for s in (servers or [])}

    def register_server(self, config: McpServerConfig, *, replace: bool = True) -> None:
        if config.name in self._servers and not replace:
            raise ValueError(f"MCP server '{config.name}' is already registered.")
        self._servers[config.name] = config

    def unregister_server(self, name: str) -> None:
        if name not in self._servers:
            raise ResourceNotFoundError(f"MCP server '{name}' is not registered.")
        del self._servers[name]

    def list_servers(self) -> list[McpServerConfig]:
        return list(self._servers.values())

    def get_server(self, name: str) -> McpServerConfig:
        if name not in self._servers:
            raise ResourceNotFoundError(f"MCP server '{name}' is not registered.")
        return self._servers[name]

    def _build_client(self, config: McpServerConfig) -> StdioMcpClient | SseMcpClient:
        if config.transport == "stdio":
            return StdioMcpClient(config)
        return SseMcpClient(config)

    async def discover_tools(self, server_name: str) -> list[McpToolInfo]:
        config = self.get_server(server_name)
        async with self._build_client(config) as client:
            tools = await client.list_tools()
        if config.allowed_tools is not None:
            allowed = set(config.allowed_tools)
            return [t for t in tools if t.name in allowed]
        return tools

    async def call_tool(
        self,
        server_name: str,
        tool_name: str,
        arguments: dict[str, Any] | None = None,
    ) -> McpCallResult:
        config = self.get_server(server_name)
        if config.allowed_tools is not None and tool_name not in config.allowed_tools:
            raise McpToolDeniedError(
                f"Tool '{tool_name}' is not allowlisted for MCP server '{server_name}'."
            )
        try:
            async with self._build_client(config) as client:
                result = await client.call_tool(tool_name, arguments)
        except McpError as exc:
            return McpCallResult(
                ok=False,
                server=server_name,
                tool=tool_name,
                is_error=True,
                error=redact_secrets(str(exc)),
            )
        return result.model_copy(
            update={
                "content": _redact_payload(result.content),
                "structured_content": _redact_payload(result.structured_content),
                "error": redact_secrets(result.error) if result.error else None,
            }
        )


@lru_cache(maxsize=1)
def get_mcp_registry() -> McpToolRegistry:
    """Process-wide registry preloaded from MCP_SERVERS_JSON / MCP_SERVERS_FILE."""
    from agent_engine.mcp.config import load_mcp_server_configs

    return McpToolRegistry(load_mcp_server_configs())
