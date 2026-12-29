"""Shared bounded data models and summary builders for MCP discovery.

Used by ``mcp_python``, ``mcp_jsts``, ``mcp_config``, ``python_analyzer``, and
``detector`` so MCP evidence stays consolidated in one ``TechnologyMatch``
without circular imports or secret-bearing free text.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

MAX_MCP_CONFIGURED_SERVERS = 50
MAX_MCP_SOURCE_FILES = 40
MAX_MCP_SET_ITEMS = 20

# Internal ScopeStack framework tags for verified Python MCP SDK imports.
MCP_PY_SDK_FW = "mcp_python_sdk"
MCP_PY_FASTMCP_FW = "mcp_fastmcp"
MCP_PY_INTERNAL_FWS: frozenset[str] = frozenset({MCP_PY_SDK_FW, MCP_PY_FASTMCP_FW})


def normalize_mcp_transport(raw_value: str | None) -> str | None:
    """Normalize known MCP transport identifiers to canonical snake_case tokens."""
    if not raw_value:
        return None
    lower = raw_value.strip().lower().replace("-", "_")
    if lower == "stdio":
        return "stdio"
    if lower in {"streamable_http", "streamablehttp"}:
        return "streamable_http"
    if lower == "http":
        return "http"
    if lower == "sse":
        return "sse"
    return None


@dataclass
class MCPData:
    """Bounded Model Context Protocol (MCP) structural metadata."""

    sdk_variants: set[str] = field(default_factory=set)
    api_generations: set[str] = field(default_factory=set)
    manifest_sdk_variants: set[str] = field(default_factory=set)
    manifest_api_generations: set[str] = field(default_factory=set)
    detection_methods: set[str] = field(default_factory=set)
    transport_types: set[str] = field(default_factory=set)
    handler_kinds: set[str] = field(default_factory=set)
    server_count: int = 0
    client_count: int = 0
    tool_registration_count: int = 0
    resource_registration_count: int = 0
    prompt_registration_count: int = 0
    server_handler_count: int = 0
    client_call_count: int = 0
    configured_servers: list[dict[str, Any]] = field(default_factory=list)
    configured_server_keys: set[tuple[str, str, str]] = field(default_factory=set)
    config_files: set[str] = field(default_factory=set)
    config_parse_errors: int = 0
    config_error_files: list[str] = field(default_factory=list)
    source_files: set[str] = field(default_factory=set)
    source_parse_errors: int = 0
    js_ts_dynamic_count: int = 0
    configured_servers_truncated: bool = False
    source_files_truncated: bool = False
    config_files_truncated: bool = False
    sdk_variants_truncated: bool = False
    transports_truncated: bool = False

    def add_sdk_variant(self, variant: str) -> None:
        if variant in self.sdk_variants:
            return
        if len(self.sdk_variants) >= MAX_MCP_SET_ITEMS:
            self.sdk_variants_truncated = True
            return
        self.sdk_variants.add(variant)

    def add_transport(self, transport: str) -> None:
        normalized = normalize_mcp_transport(transport)
        if not normalized or normalized in self.transport_types:
            return
        if len(self.transport_types) >= MAX_MCP_SET_ITEMS:
            self.transports_truncated = True
            return
        self.transport_types.add(normalized)

    def add_source_file(self, rel_path: str) -> None:
        if rel_path in self.source_files:
            return
        if len(self.source_files) >= MAX_MCP_SOURCE_FILES:
            self.source_files_truncated = True
            return
        self.source_files.add(rel_path)

    def add_config_file(self, rel_path: str) -> None:
        if rel_path in self.config_files:
            return
        if len(self.config_files) >= MAX_MCP_SOURCE_FILES:
            self.config_files_truncated = True
            return
        self.config_files.add(rel_path)


def has_mcp_server_evidence(data: MCPData) -> bool:
    return (
        data.server_count > 0
        or data.tool_registration_count > 0
        or data.resource_registration_count > 0
        or data.prompt_registration_count > 0
        or data.server_handler_count > 0
    )


def has_mcp_client_evidence(data: MCPData) -> bool:
    return data.client_count > 0 or data.client_call_count > 0


def resolve_mcp_roles(data: MCPData) -> tuple[str, list[str]]:
    """Return ``(primary_role, roles_list)`` for MCP summary metadata."""
    has_server = has_mcp_server_evidence(data)
    has_client = has_mcp_client_evidence(data)
    has_config = bool(data.configured_servers)

    roles: list[str] = []
    if has_server:
        roles.append("server")
    if has_client:
        roles.append("client")
    if has_config:
        roles.append("configuration")

    if has_server and has_client:
        primary = "both"
    elif has_server:
        primary = "server"
    elif has_client:
        primary = "client"
    elif has_config:
        primary = "configuration"
    else:
        primary = "unknown"
    return primary, sorted(roles)


def build_mcp_summary_details(
    data: MCPData,
    *,
    status_value: str,
    py_parse_failures: int,
) -> dict[str, Any]:
    """Build bounded structured summary metadata for ``Model Context Protocol (MCP)``."""
    primary_role, roles = resolve_mcp_roles(data)
    all_sdks = sorted(data.sdk_variants | data.manifest_sdk_variants)
    all_gens = sorted(data.api_generations | data.manifest_api_generations)
    total_parse_errors = py_parse_failures + data.config_parse_errors
    methods = sorted(data.detection_methods)
    primary_method = (
        methods[0] if len(methods) == 1 else ("multi_source" if methods else "unknown")
    )
    return {
        "framework": "mcp",
        "detection_method": primary_method,
        "detection_methods": methods,
        "source_verification": (
            status_value
            if status_value == "source_confirmed"
            else ("unknown" if py_parse_failures > 0 else status_value)
        ),
        "role": primary_role,
        "roles": roles,
        "sdk_variants": all_sdks,
        "source_sdk_variants": sorted(data.sdk_variants),
        "manifest_sdk_variants": sorted(data.manifest_sdk_variants),
        "api_generations": all_gens,
        "source_api_generations": sorted(data.api_generations),
        "manifest_api_generations": sorted(data.manifest_api_generations),
        "server_count": data.server_count,
        "client_count": data.client_count,
        "tool_registration_count": data.tool_registration_count,
        "resource_registration_count": data.resource_registration_count,
        "prompt_registration_count": data.prompt_registration_count,
        "server_handler_count": data.server_handler_count,
        "client_call_count": data.client_call_count,
        "handler_kinds": sorted(data.handler_kinds),
        "transport_types": sorted(data.transport_types),
        "configured_server_count": len(data.configured_servers),
        "configured_servers": data.configured_servers,
        "config_files": sorted(data.config_files),
        "config_parse_errors": data.config_parse_errors,
        "source_files": sorted(data.source_files),
        "source_parse_errors": total_parse_errors,
        "python_parse_errors": py_parse_failures,
        "configured_servers_truncated": data.configured_servers_truncated,
        "source_files_truncated": data.source_files_truncated,
        "config_files_truncated": data.config_files_truncated,
        "sdk_variants_truncated": data.sdk_variants_truncated,
        "transports_truncated": data.transports_truncated,
        "runtime_verified": False,
    }
