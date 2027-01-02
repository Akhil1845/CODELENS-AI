"""Focused Python AST discovery helpers for Model Context Protocol (MCP).

Plugs into the single-pass ``_PythonAgentAnalyzer`` in ``python_analyzer.py``
so MCP shares lexical scope tracking, shadowing, reassignment invalidation,
and parse-error isolation with LangGraph, LangChain, CrewAI, AutoGen, and
CodeLens ``BaseAgent``.

Covers:
    - Official Python ``mcp`` SDK (``FastMCP``, ``MCPServer``, low-level
      ``Server``, ``Client``, ``ClientSession``, ``stdio_server``,
      ``SseServerTransport``, ``StreamableHTTPSessionManager``,
      ``stdio_client``, ``StdioServerParameters``, ``streamablehttp_client``,
      ``streamable_http_client``, ``sse_client``).
    - Standalone ``fastmcp`` package (``FastMCP``, ``Client``).

Never executes repository code or captures tool descriptions, prompt templates,
resource contents, credentials, or function argument values.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
from typing import Any

from intelligence.discovery.agents.mcp_types import (
    MCP_PY_FASTMCP_FW,
    MCP_PY_INTERNAL_FWS,
    MCP_PY_SDK_FW,
    MCPData,
    normalize_mcp_transport,
)
from intelligence.discovery.agents.scope import (
    ModuleBinding,
    SymbolBinding,
    VarBinding,
    dotted_name,
    safe_static_string,
)
from intelligence.evidence.collector import make_line_evidence
from intelligence.repository.scanner import ScannedFile
from shared.enums import EvidenceStatus

_MCP_SERVER_CLASSES: frozenset[str] = frozenset({"FastMCP", "MCPServer", "Server"})
_MCP_CLIENT_CLASSES: frozenset[str] = frozenset({"Client", "ClientSession"})
_MCP_SERVER_TRANSPORTS: dict[str, str] = {
    "stdio_server": "stdio",
    "SseServerTransport": "sse",
    "StreamableHTTPSessionManager": "streamable_http",
}
_MCP_CLIENT_TRANSPORTS: dict[str, str] = {
    "stdio_client": "stdio",
    "StdioServerParameters": "stdio",
    "streamablehttp_client": "streamable_http",
    "streamable_http_client": "streamable_http",
    "sse_client": "sse",
}
_MCP_ALL_TRANSPORTS: dict[str, str] = {**_MCP_SERVER_TRANSPORTS, **_MCP_CLIENT_TRANSPORTS}
_MCP_LEGACY_SSE_SYMBOLS: frozenset[str] = frozenset({"SseServerTransport", "sse_client"})

_MCP_SUBMODULES: frozenset[str] = frozenset({"server", "client", "types"})
_MCP_SERVER_SUBMODULES: frozenset[str] = frozenset(
    {"fastmcp", "lowlevel", "stdio", "sse", "streamable_http"}
)
_MCP_CLIENT_SUBMODULES: frozenset[str] = frozenset(
    {"session", "stdio", "sse", "streamable_http"}
)
_FASTMCP_SUBMODULES: frozenset[str] = frozenset({"server", "client"})

_MCP_LOWLEVEL_INIT_HANDLERS: dict[str, str] = {
    "on_list_tools": "list_tools",
    "on_call_tool": "call_tool",
    "on_list_resources": "list_resources",
    "on_read_resource": "read_resource",
    "on_list_prompts": "list_prompts",
    "on_get_prompt": "get_prompt",
}

_MCP_SERVER_DECORATORS: frozenset[str] = frozenset(
    {
        "tool",
        "resource",
        "prompt",
        "list_tools",
        "call_tool",
        "list_resources",
        "list_resource_templates",
        "read_resource",
        "list_prompts",
        "get_prompt",
    }
)
_MCP_SERVER_ADD_METHODS: frozenset[str] = frozenset({"add_tool", "add_resource", "add_prompt"})
_MCP_SERVER_LIFECYCLE_METHODS: dict[str, str | None] = {
    "run": None,
    "run_async": None,
    "run_stdio_async": "stdio",
    "run_sse_async": "sse",
    "sse_app": "sse",
    "run_streamable_http_async": "streamable_http",
    "streamable_http_app": "streamable_http",
    "http_app": "http",
}
_MCP_CLIENT_METHODS: frozenset[str] = frozenset(
    {
        "initialize",
        "list_tools",
        "call_tool",
        "list_resources",
        "list_resource_templates",
        "read_resource",
        "list_prompts",
        "get_prompt",
        "ping",
    }
)


@dataclass(frozen=True)
class MCPImportMatch:
    """Result of matching a Python import against official MCP / FastMCP modules."""

    internal_fw: str
    is_submodule: bool = False
    sdk_variant: str = "mcp_python_sdk"
    confidence: float = 0.8
    evidence_kind: str = "import"


def is_mcp_internal_fw(internal_fw: str) -> bool:
    return internal_fw in MCP_PY_INTERNAL_FWS


def sdk_variant_for_internal(internal_fw: str) -> str:
    return "fastmcp_standalone" if internal_fw == MCP_PY_FASTMCP_FW else "mcp_python_sdk"


def match_mcp_python_import(
    module_name: str, symbol_name: str | None
) -> MCPImportMatch | None:
    """Match an import statement against verified ``mcp`` and ``fastmcp`` SDK symbols."""
    # --- Standalone fastmcp ---
    if module_name == "fastmcp":
        if symbol_name is None or symbol_name in _FASTMCP_SUBMODULES:
            return MCPImportMatch(
                internal_fw=MCP_PY_FASTMCP_FW,
                is_submodule=True,
                sdk_variant="fastmcp_standalone",
            )
        if symbol_name in {"FastMCP", "Client"}:
            return MCPImportMatch(
                internal_fw=MCP_PY_FASTMCP_FW,
                sdk_variant="fastmcp_standalone",
            )
        return None
    if module_name == "fastmcp.server" or module_name.startswith("fastmcp.server."):
        if symbol_name is None:
            return MCPImportMatch(
                internal_fw=MCP_PY_FASTMCP_FW,
                is_submodule=True,
                sdk_variant="fastmcp_standalone",
            )
        if symbol_name == "FastMCP":
            return MCPImportMatch(
                internal_fw=MCP_PY_FASTMCP_FW,
                sdk_variant="fastmcp_standalone",
            )
        return None
    if module_name == "fastmcp.client" or module_name.startswith("fastmcp.client."):
        if symbol_name is None:
            return MCPImportMatch(
                internal_fw=MCP_PY_FASTMCP_FW,
                is_submodule=True,
                sdk_variant="fastmcp_standalone",
            )
        if symbol_name == "Client":
            return MCPImportMatch(
                internal_fw=MCP_PY_FASTMCP_FW,
                sdk_variant="fastmcp_standalone",
            )
        return None

    # --- Official mcp Python SDK ---
    if module_name == "mcp":
        if symbol_name is None or symbol_name in _MCP_SUBMODULES:
            return MCPImportMatch(internal_fw=MCP_PY_SDK_FW, is_submodule=True)
        if symbol_name in (_MCP_CLIENT_CLASSES | {"StdioServerParameters"}):
            return MCPImportMatch(internal_fw=MCP_PY_SDK_FW)
        return None

    if module_name == "mcp.server" or module_name.startswith("mcp.server."):
        if symbol_name is None:
            return MCPImportMatch(internal_fw=MCP_PY_SDK_FW, is_submodule=True)
        if module_name == "mcp.server" and symbol_name in _MCP_SERVER_SUBMODULES:
            return MCPImportMatch(internal_fw=MCP_PY_SDK_FW, is_submodule=True)
        if symbol_name in (_MCP_SERVER_CLASSES | set(_MCP_SERVER_TRANSPORTS)):
            return MCPImportMatch(internal_fw=MCP_PY_SDK_FW)
        return None

    if module_name == "mcp.client" or module_name.startswith("mcp.client."):
        if symbol_name is None:
            return MCPImportMatch(internal_fw=MCP_PY_SDK_FW, is_submodule=True)
        if module_name == "mcp.client" and symbol_name in _MCP_CLIENT_SUBMODULES:
            return MCPImportMatch(internal_fw=MCP_PY_SDK_FW, is_submodule=True)
        if symbol_name in (_MCP_CLIENT_CLASSES | set(_MCP_CLIENT_TRANSPORTS)):
            return MCPImportMatch(internal_fw=MCP_PY_SDK_FW)
        return None

    if module_name == "mcp.types" or module_name.startswith("mcp.types."):
        return MCPImportMatch(
            internal_fw=MCP_PY_SDK_FW,
            is_submodule=(symbol_name is None),
            confidence=0.7,
            evidence_kind="types_import",
        )

    return None


def classify_mcp_symbol_call(binding: SymbolBinding) -> tuple[str, str, str] | None:
    """Return ``("mcp", kind, symbol)`` for a verified MCP constructor or transport call."""
    fw, sym, mod = binding.framework, binding.symbol, binding.module
    if fw == MCP_PY_FASTMCP_FW:
        if sym == "FastMCP":
            return "mcp", "mcp_server_init", sym
        if sym == "Client":
            return "mcp", "mcp_client_init", sym
        return None
    if fw == MCP_PY_SDK_FW:
        if sym in _MCP_SERVER_CLASSES and mod.startswith("mcp.server"):
            return "mcp", "mcp_server_init", sym
        if sym in _MCP_CLIENT_CLASSES and (mod == "mcp" or mod.startswith("mcp.client")):
            return "mcp", "mcp_client_init", sym
        if sym in _MCP_ALL_TRANSPORTS:
            return "mcp", "mcp_transport_init", sym
    return None


def classify_mcp_module_attr_call(
    binding: ModuleBinding, rest: str
) -> tuple[str, str, str, str] | None:
    """Return ``("mcp", internal_fw, kind, symbol)`` for ``alias.<rest>(...)``."""
    fw, mod = binding.framework, binding.module
    if fw == MCP_PY_FASTMCP_FW:
        parts = rest.split(".")
        sym = parts[-1]
        if (
            (mod == "fastmcp" and len(parts) == 1 and sym == "FastMCP")
            or (mod == "fastmcp" and parts == ["server", "FastMCP"])
            or (mod.startswith("fastmcp.server") and len(parts) == 1 and sym == "FastMCP")
        ):
            return "mcp", fw, "mcp_server_init", "FastMCP"
        if (
            (mod == "fastmcp" and len(parts) == 1 and sym == "Client")
            or (mod == "fastmcp" and parts == ["client", "Client"])
            or (mod.startswith("fastmcp.client") and len(parts) == 1 and sym == "Client")
        ):
            return "mcp", fw, "mcp_client_init", "Client"
        return None

    if fw != MCP_PY_SDK_FW:
        return None

    parts = rest.split(".")
    sym = parts[-1]
    if mod == "mcp":
        if len(parts) == 1 and sym in (_MCP_CLIENT_CLASSES | {"StdioServerParameters"}):
            kind = "mcp_client_init" if sym in _MCP_CLIENT_CLASSES else "mcp_transport_init"
            return "mcp", fw, kind, sym
        if len(parts) >= 2 and parts[0] == "server":
            if sym in _MCP_SERVER_CLASSES and len(parts) <= 4:
                return "mcp", fw, "mcp_server_init", sym
            if sym in _MCP_SERVER_TRANSPORTS and len(parts) <= 4:
                return "mcp", fw, "mcp_transport_init", sym
        if len(parts) >= 2 and parts[0] == "client":
            if sym in _MCP_CLIENT_CLASSES and len(parts) <= 3:
                return "mcp", fw, "mcp_client_init", sym
            if sym in _MCP_CLIENT_TRANSPORTS and len(parts) <= 3:
                return "mcp", fw, "mcp_transport_init", sym
        return None

    if mod.startswith("mcp.server"):
        if len(parts) <= 3:
            if sym in _MCP_SERVER_CLASSES:
                return "mcp", fw, "mcp_server_init", sym
            if sym in _MCP_SERVER_TRANSPORTS:
                return "mcp", fw, "mcp_transport_init", sym
        return None

    if mod.startswith("mcp.client"):
        if len(parts) <= 2:
            if sym in _MCP_CLIENT_CLASSES:
                return "mcp", fw, "mcp_client_init", sym
            if sym in _MCP_CLIENT_TRANSPORTS:
                return "mcp", fw, "mcp_transport_init", sym
        return None

    return None


def _record_server_capability(mcp: MCPData, capability: str) -> None:
    if capability in {"tool", "add_tool", "call_tool"}:
        mcp.tool_registration_count += 1
        mcp.handler_kinds.add(capability)
    elif capability in {"resource", "add_resource", "read_resource"}:
        mcp.resource_registration_count += 1
        mcp.handler_kinds.add(capability)
    elif capability in {"prompt", "add_prompt", "get_prompt"}:
        mcp.prompt_registration_count += 1
        mcp.handler_kinds.add(capability)
    elif capability in {"list_tools", "list_resources", "list_resource_templates", "list_prompts"}:
        mcp.server_handler_count += 1
        mcp.handler_kinds.add(capability)


def record_mcp_python_call(
    *,
    file: ScannedFile,
    line_no: int | None,
    internal_fw: str,
    kind: str,
    sym: str,
    callee: str,
    call: ast.Call,
    add_active: Any,
    mcp: MCPData,
) -> VarBinding | None:
    """Record a verified Python MCP constructor or transport call (``snippet=None``)."""
    sdk_variant = sdk_variant_for_internal(internal_fw)
    mcp.add_sdk_variant(sdk_variant)
    mcp.detection_methods.add("python_ast")
    mcp.add_source_file(file.relative_path)

    if kind == "mcp_server_init":
        mcp.server_count += 1
        handler_kwargs: list[str] = []
        for kw in call.keywords:
            if kw.arg and kw.arg in _MCP_LOWLEVEL_INIT_HANDLERS:
                cap = _MCP_LOWLEVEL_INIT_HANDLERS[kw.arg]
                _record_server_capability(mcp, cap)
                handler_kwargs.append(cap)
        details: dict[str, Any] = {
            "framework": "mcp",
            "detection_method": "python_ast_init",
            "evidence_kind": "mcp_server_init",
            "role": "server",
            "sdk_variant": sdk_variant,
            "symbol": sym,
            "callee": callee,
        }
        if handler_kwargs:
            details["handlers"] = sorted(set(handler_kwargs))
        add_active(
            make_line_evidence(
                file,
                line_number=line_no,
                snippet=None,
                collector="agent_detector",
                status=EvidenceStatus.SOURCE_CONFIRMED,
                confidence=0.96,
                details=details,
            ),
            f"mcp_server_init:{sym}",
        )
        return VarBinding(framework=internal_fw, kind="mcp_server", symbol=sym)

    if kind == "mcp_client_init":
        mcp.client_count += 1
        add_active(
            make_line_evidence(
                file,
                line_number=line_no,
                snippet=None,
                collector="agent_detector",
                status=EvidenceStatus.SOURCE_CONFIRMED,
                confidence=0.96,
                details={
                    "framework": "mcp",
                    "detection_method": "python_ast_init",
                    "evidence_kind": "mcp_client_init",
                    "role": "client",
                    "sdk_variant": sdk_variant,
                    "symbol": sym,
                    "callee": callee,
                },
            ),
            f"mcp_client_init:{sym}",
        )
        return VarBinding(framework=internal_fw, kind="mcp_client", symbol=sym)

    if kind == "mcp_transport_init":
        transport = _MCP_ALL_TRANSPORTS.get(sym)
        if transport:
            mcp.add_transport(transport)
        if sym in _MCP_LEGACY_SSE_SYMBOLS:
            mcp.api_generations.add("legacy_sse")
        role = "server" if sym in _MCP_SERVER_TRANSPORTS else "client"
        add_active(
            make_line_evidence(
                file,
                line_number=line_no,
                snippet=None,
                collector="agent_detector",
                status=EvidenceStatus.SOURCE_CONFIRMED,
                confidence=0.95,
                details={
                    "framework": "mcp",
                    "detection_method": "python_ast_transport",
                    "evidence_kind": "mcp_transport_init",
                    "role": role,
                    "sdk_variant": sdk_variant,
                    "symbol": sym,
                    "transport": transport,
                    "callee": callee,
                },
            ),
            f"mcp_transport:{sym}",
        )
        return VarBinding(framework=internal_fw, kind="mcp_transport", symbol=transport or sym)

    return None


def record_mcp_server_decorator(
    *,
    file: ScannedFile,
    line_no: int | None,
    binding: VarBinding,
    decorator_attr: str,
    target_name: str,
    add_active: Any,
    mcp: MCPData,
) -> bool:
    """Record ``@mcp_server.tool`` / ``resource`` / ``prompt`` / protocol handler decorators."""
    if not is_mcp_internal_fw(binding.framework) or binding.kind != "mcp_server":
        return False
    if decorator_attr not in _MCP_SERVER_DECORATORS:
        return False

    sdk_variant = sdk_variant_for_internal(binding.framework)
    mcp.add_sdk_variant(sdk_variant)
    mcp.detection_methods.add("python_ast")
    mcp.add_source_file(file.relative_path)
    _record_server_capability(mcp, decorator_attr)

    add_active(
        make_line_evidence(
            file,
            line_number=line_no,
            snippet=None,
            collector="agent_detector",
            status=EvidenceStatus.SOURCE_CONFIRMED,
            confidence=0.97,
            details={
                "framework": "mcp",
                "detection_method": "python_ast_decorator",
                "evidence_kind": f"mcp_server_{decorator_attr}",
                "role": "server",
                "sdk_variant": sdk_variant,
                "decorator": decorator_attr,
                "target_name": target_name,
            },
        ),
        f"mcp_decorator:{decorator_attr}:{target_name}",
    )
    return True


def record_mcp_tracked_method_call(
    *,
    file: ScannedFile,
    line_no: int | None,
    binding: VarBinding,
    method: str,
    callee: str,
    call: ast.Call,
    add_active: Any,
    mcp: MCPData,
) -> bool:
    """Record verified method calls on tracked Python MCP server or client instances."""
    if not is_mcp_internal_fw(binding.framework):
        return False
    sdk_variant = sdk_variant_for_internal(binding.framework)

    if binding.kind == "mcp_server":
        if method in _MCP_SERVER_ADD_METHODS:
            mcp.add_sdk_variant(sdk_variant)
            mcp.detection_methods.add("python_ast")
            mcp.add_source_file(file.relative_path)
            _record_server_capability(mcp, method)
            add_active(
                make_line_evidence(
                    file,
                    line_number=line_no,
                    snippet=None,
                    collector="agent_detector",
                    status=EvidenceStatus.SOURCE_CONFIRMED,
                    confidence=0.96,
                    details={
                        "framework": "mcp",
                        "detection_method": "python_ast_call",
                        "evidence_kind": f"mcp_server_{method}",
                        "role": "server",
                        "sdk_variant": sdk_variant,
                        "callee": callee,
                    },
                ),
                f"mcp_server_call:{method}",
            )
            return True

        if method in _MCP_SERVER_LIFECYCLE_METHODS:
            mcp.add_sdk_variant(sdk_variant)
            mcp.detection_methods.add("python_ast")
            mcp.add_source_file(file.relative_path)
            transport = _MCP_SERVER_LIFECYCLE_METHODS[method]
            if transport is None:
                raw_t: str | None = None
                for kw in call.keywords:
                    if kw.arg == "transport":
                        raw_t = safe_static_string(kw.value, max_length=40)
                        break
                if raw_t is None and call.args:
                    raw_t = safe_static_string(call.args[0], max_length=40)
                transport = normalize_mcp_transport(raw_t)
            if transport:
                mcp.add_transport(transport)
                if transport == "sse":
                    mcp.api_generations.add("legacy_sse")
            add_active(
                make_line_evidence(
                    file,
                    line_number=line_no,
                    snippet=None,
                    collector="agent_detector",
                    status=EvidenceStatus.SOURCE_CONFIRMED,
                    confidence=0.96,
                    details={
                        "framework": "mcp",
                        "detection_method": "python_ast_lifecycle",
                        "evidence_kind": "mcp_server_lifecycle",
                        "role": "server",
                        "sdk_variant": sdk_variant,
                        "method": method,
                        "transport": transport,
                        "callee": callee,
                    },
                ),
                f"mcp_server_lifecycle:{method}:{transport or ''}",
            )
            return True
        return False

    if binding.kind == "mcp_client" and method in _MCP_CLIENT_METHODS:
        mcp.add_sdk_variant(sdk_variant)
        mcp.detection_methods.add("python_ast")
        mcp.add_source_file(file.relative_path)
        mcp.client_call_count += 1
        add_active(
            make_line_evidence(
                file,
                line_number=line_no,
                snippet=None,
                collector="agent_detector",
                status=EvidenceStatus.SOURCE_CONFIRMED,
                confidence=0.96,
                details={
                    "framework": "mcp",
                    "detection_method": "python_ast_call",
                    "evidence_kind": "mcp_client_call",
                    "role": "client",
                    "sdk_variant": sdk_variant,
                    "method": method,
                    "callee": callee,
                },
            ),
            f"mcp_client_call:{method}",
        )
        return True

    return False


def resolve_mcp_decorator_target(
    dec_node: ast.expr,
    var_bindings: dict[str, VarBinding],
) -> tuple[VarBinding, str] | None:
    """Return ``(server_binding, decorator_attr)`` for ``@server.tool`` or ``@server.tool()``."""
    target = dec_node.func if isinstance(dec_node, ast.Call) else dec_node
    if not isinstance(target, ast.Attribute):
        return None
    attr = target.attr
    if attr not in _MCP_SERVER_DECORATORS:
        return None
    receiver_name = dotted_name(target.value)
    if not receiver_name:
        return None
    binding = var_bindings.get(receiver_name)
    if binding is not None and is_mcp_internal_fw(binding.framework) and binding.kind == "mcp_server":
        return binding, attr
    return None
