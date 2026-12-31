"""Pydantic models and exceptions for live stdio and SSE MCP tool execution."""

from __future__ import annotations

import os
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from shared.exceptions import CodeLensError

_SAFE_BASE_ENV: tuple[str, ...] = ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "PYTHONIOENCODING")


class McpError(CodeLensError):
    """Base error for MCP transport, protocol, or authorization failures."""

    def __init__(self, message: str, *, code: str = "mcp_error") -> None:
        super().__init__(message, code=code)


class McpTransportError(McpError):
    def __init__(self, message: str) -> None:
        super().__init__(message, code="mcp_transport_error")


class McpProtocolError(McpError):
    def __init__(self, message: str) -> None:
        super().__init__(message, code="mcp_protocol_error")


class McpToolDeniedError(McpError):
    def __init__(self, message: str) -> None:
        super().__init__(message, code="mcp_tool_denied")


class McpServerConfig(BaseModel):
    """Configuration for a stdio subprocess or HTTP+SSE MCP server (never holds raw secrets)."""

    name: str = Field(min_length=1, max_length=80)
    transport: Literal["stdio", "sse"]
    command: list[str] = Field(default_factory=list)
    cwd: str | None = None
    env_allowlist: list[str] = Field(default_factory=list)
    url: str | None = None
    # Maps HTTP header name -> environment variable name containing its value.
    headers_env: dict[str, str] = Field(default_factory=dict)
    timeout_seconds: float = Field(default=30.0, gt=0.0, le=300.0)
    allowed_tools: list[str] | None = None

    @model_validator(mode="after")
    def _validate_transport_fields(self) -> McpServerConfig:
        if self.transport == "stdio" and not self.command:
            raise ValueError("stdio MCP server requires a non-empty command list.")
        if self.transport == "sse" and not (self.url and self.url.startswith(("http://", "https://"))):
            raise ValueError("sse MCP server requires an http:// or https:// url.")
        return self

    def build_subprocess_env(self) -> dict[str, str]:
        """Pass only safe base variables plus explicitly allowlisted env var names."""
        env: dict[str, str] = {}
        for key in (*_SAFE_BASE_ENV, *self.env_allowlist):
            val = os.environ.get(key)
            if val is not None:
                env[key] = val
        return env

    def build_headers(self) -> dict[str, str]:
        """Resolve configured header values strictly from environment variables."""
        headers: dict[str, str] = {}
        for header_name, env_name in self.headers_env.items():
            val = os.environ.get(env_name)
            if val:
                headers[header_name] = val
        return headers


class McpToolInfo(BaseModel):
    """Metadata describing a tool advertised by an MCP server."""

    server: str
    name: str
    description: str = ""
    input_schema: dict[str, Any] = Field(default_factory=dict)


class McpCallResult(BaseModel):
    """Structured outcome of executing an MCP tool call."""

    ok: bool
    server: str
    tool: str
    content: list[dict[str, Any]] = Field(default_factory=list)
    structured_content: Any = None
    is_error: bool = False
    error: str | None = None
    duration_ms: float = 0.0
