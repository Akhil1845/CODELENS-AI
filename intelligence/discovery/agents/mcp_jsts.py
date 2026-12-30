"""Lightweight static JavaScript/TypeScript MCP discovery.

Supports both official TypeScript SDK generations without external parser
dependencies or executing repository code:
    - Legacy monolithic v1 SDK: ``@modelcontextprotocol/sdk`` (and subpaths)
    - Newer split SDK: ``@modelcontextprotocol/server``, ``@modelcontextprotocol/client``

Reuses ``_filter_non_python_lines`` so comments and unrelated string literals
containing ``@modelcontextprotocol`` never produce source-confirmed findings.
Every emitted ``EvidenceItem`` sets ``snippet=None``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from intelligence.detectors.pattern_matcher import _filter_non_python_lines
from intelligence.discovery.agents.mcp_types import MCPData
from intelligence.evidence.collector import make_line_evidence
from intelligence.repository.scanner import ScannedFile
from shared.enums import EvidenceStatus

_JS_TS_EXTENSIONS: frozenset[str] = frozenset(
    {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts"}
)

# Anchored import/require patterns (multi-line safe without crossing statements/quotes).
_ESM_IMPORT_RE = re.compile(
    r"""\bimport\s+(?:(type)\s+)?([A-Za-z0-9_${},\s*]+?)\s+from\s+(['"])(@modelcontextprotocol/(?:sdk|server|client)(?:/[^'"\s]*)?)\3""",
)
_CJS_REQUIRE_RE = re.compile(
    r"""\b(?:const|let|var)\s+(\{[^};]+\}|[A-Za-z_$][A-Za-z0-9_$]*)\s*=\s*require\s*\(\s*(['"])(@modelcontextprotocol/(?:sdk|server|client)(?:/[^'"\s]*)?)\2\s*\)""",
)
_DYNAMIC_IMPORT_RE = re.compile(
    r"""\bimport\s*\(\s*(['"])(@modelcontextprotocol/(?:sdk|server|client)(?:/[^'"\s]*)?)\1\s*\)"""
)
_LOCAL_SHADOW_RE = re.compile(r"\b(?:class|function)\s+([A-Za-z_$][A-Za-z0-9_$]*)\b")
_NEW_VAR_RE = re.compile(
    r"""\b(?:const|let|var)\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*=\s*new\s+([A-Za-z_$][A-Za-z0-9_$]*(?:\.[A-Za-z_$][A-Za-z0-9_$]*)?)\s*\("""
)
_NEW_BARE_RE = re.compile(
    r"""\bnew\s+([A-Za-z_$][A-Za-z0-9_$]*(?:\.[A-Za-z_$][A-Za-z0-9_$]*)?)\s*\("""
)
_METHOD_CALL_RE = re.compile(
    r"""\b([A-Za-z_$][A-Za-z0-9_$]*)\s*\.\s*([A-Za-z_$][A-Za-z0-9_$]*)\s*\("""
)

_SERVER_CLASSES: frozenset[str] = frozenset({"McpServer", "Server"})
_CLIENT_CLASSES: frozenset[str] = frozenset({"Client"})
_TRANSPORTS: dict[str, tuple[str, str]] = {
    "StdioServerTransport": ("stdio", "server"),
    "StdioClientTransport": ("stdio", "client"),
    "StreamableHTTPServerTransport": ("streamable_http", "server"),
    "StreamableHTTPClientTransport": ("streamable_http", "client"),
    "SSEServerTransport": ("sse", "server"),
    "SSEClientTransport": ("sse", "client"),
}
_SERVER_METHODS: dict[str, str] = {
    "registerTool": "tool",
    "tool": "tool",
    "registerResource": "resource",
    "resource": "resource",
    "registerPrompt": "prompt",
    "prompt": "prompt",
    "setRequestHandler": "handler",
    "connect": "lifecycle",
}
_CLIENT_METHODS: frozenset[str] = frozenset(
    {
        "connect",
        "listTools",
        "callTool",
        "listResources",
        "listResourceTemplates",
        "readResource",
        "listPrompts",
        "getPrompt",
        "ping",
    }
)


@dataclass(frozen=True)
class _JSSymbolAlias:
    symbol: str
    sdk_variant: str
    api_generation: str
    pkg_role: str  # "server" | "client" | "both"


@dataclass(frozen=True)
class _JSNamespaceAlias:
    sdk_variant: str
    api_generation: str
    pkg_role: str


def _classify_pkg(pkg_spec: str) -> tuple[str, str, str] | None:
    if pkg_spec == "@modelcontextprotocol/sdk" or pkg_spec.startswith("@modelcontextprotocol/sdk/"):
        role = "both"
        if "/server" in pkg_spec:
            role = "server"
        elif "/client" in pkg_spec:
            role = "client"
        return "ts_sdk_v1", "v1_monolithic", role
    if pkg_spec == "@modelcontextprotocol/server" or pkg_spec.startswith(
        "@modelcontextprotocol/server/"
    ):
        return "ts_split_server", "v2_split", "server"
    if pkg_spec == "@modelcontextprotocol/client" or pkg_spec.startswith(
        "@modelcontextprotocol/client/"
    ):
        return "ts_split_client", "v2_split", "client"
    return None


def _line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def _parse_named_clause(clause: str, *, sep: str) -> list[tuple[str, str]]:
    """Parse ``{ A as B, C }`` (ESM) or ``{ A: B, C }`` (CJS)."""
    pairs: list[tuple[str, str]] = []
    for raw in clause.split(","):
        item = raw.strip()
        if not item:
            continue
        if re.match(r"^type\s+", item):
            continue
        if sep == "as":
            parts = re.split(r"\s+as\s+", item, maxsplit=1)
        else:
            parts = [p.strip() for p in item.split(":", 1)]
        orig = parts[0].strip()
        local = parts[1].strip() if len(parts) == 2 else orig
        if re.fullmatch(r"[A-Za-z_$][A-Za-z0-9_$]*", orig) and re.fullmatch(
            r"[A-Za-z_$][A-Za-z0-9_$]*", local
        ):
            pairs.append((orig, local))
    return pairs


def _symbol_allowed(sym: str, pkg_role: str) -> bool:
    if sym in _SERVER_CLASSES:
        return pkg_role in {"server", "both"}
    if sym in _CLIENT_CLASSES:
        return pkg_role in {"client", "both"}
    if sym in _TRANSPORTS:
        _, t_role = _TRANSPORTS[sym]
        return pkg_role in {t_role, "both"}
    return False


def _filter_extension(ext: str) -> str:
    if ext in {".mjs", ".cjs"}:
        return ".js"
    if ext in {".mts", ".cts"}:
        return ".ts"
    return ext


def _resolve_ctor(
    callee: str,
    sym_aliases: dict[str, _JSSymbolAlias],
    ns_aliases: dict[str, _JSNamespaceAlias],
    shadowed: set[str],
) -> tuple[str, str, str, str] | None:
    """Return ``(symbol, sdk_variant, api_generation, pkg_role)`` if verified MCP constructor."""
    if callee in shadowed:
        return None
    if callee in sym_aliases:
        sa = sym_aliases[callee]
        if _symbol_allowed(sa.symbol, sa.pkg_role):
            return sa.symbol, sa.sdk_variant, sa.api_generation, sa.pkg_role
        return None
    if "." in callee:
        ns, sym = callee.split(".", 1)
        if ns in ns_aliases and ns not in shadowed and _symbol_allowed(sym, ns_aliases[ns].pkg_role):
            na = ns_aliases[ns]
            return sym, na.sdk_variant, na.api_generation, na.pkg_role
    return None


def analyze_jsts_mcp_file(
    file: ScannedFile,
    *,
    mcp: MCPData,
    add_active: Any,
    add_import: Any,
) -> bool:
    """Inspect one JS/TS file statically for verified MCP imports and usage.

    Returns ``True`` if the file was a supported JS/TS file that was analyzed.
    """
    ext = file.extension.lower()
    if ext not in _JS_TS_EXTENSIONS or not file.is_readable or file.scan_status != "scanned":
        return False
    if not isinstance(file.content, str):
        return False

    raw_lines = file.content.splitlines()
    filtered_lines = _filter_non_python_lines(_filter_extension(ext), raw_lines)
    code = "\n".join(filtered_lines)

    sym_aliases: dict[str, _JSSymbolAlias] = {}
    ns_aliases: dict[str, _JSNamespaceAlias] = {}
    matched_any_import = False

    def _record_imp(
        line_no: int, pkg_spec: str, sdk_variant: str, api_gen: str, sym: str | None = None
    ) -> None:
        nonlocal matched_any_import
        matched_any_import = True
        mcp.add_sdk_variant(sdk_variant)
        mcp.api_generations.add(api_gen)
        mcp.detection_methods.add("js_ts_static")
        mcp.add_source_file(file.relative_path)
        details: dict[str, Any] = {
            "framework": "mcp",
            "detection_method": "js_ts_import",
            "evidence_kind": "import",
            "imported_module": pkg_spec,
            "sdk_variant": sdk_variant,
            "api_generation": api_gen,
        }
        if sym:
            details["imported_symbol"] = sym
        add_import(
            make_line_evidence(
                file,
                line_number=line_no,
                snippet=None,
                collector="agent_detector",
                status=EvidenceStatus.INFERRED,
                confidence=0.8,
                details=details,
            )
        )

    for match in _ESM_IMPORT_RE.finditer(code):
        type_kw = match.group(1)
        clause = match.group(2).strip()
        pkg_spec = match.group(4)
        # Skip pure `import type ...` declarations.
        if type_kw:
            continue
        info = _classify_pkg(pkg_spec)
        if info is None:
            continue
        sdk_variant, api_gen, pkg_role = info
        line_no = _line_of(code, match.start())

        ns_match = re.search(r"\*\s+as\s+([A-Za-z_$][A-Za-z0-9_$]*)", clause)
        if ns_match:
            ns_aliases[ns_match.group(1)] = _JSNamespaceAlias(sdk_variant, api_gen, pkg_role)
            _record_imp(line_no, pkg_spec, sdk_variant, api_gen, "*")

        named_match = re.search(r"\{([^}]*)\}", clause)
        if named_match:
            pairs = _parse_named_clause(named_match.group(1), sep="as")
            if not pairs:
                # All named specifiers were TypeScript `type`-only imports.
                if not ns_match:
                    continue
            else:
                for orig, local in pairs:
                    if _symbol_allowed(orig, pkg_role):
                        sym_aliases[local] = _JSSymbolAlias(orig, sdk_variant, api_gen, pkg_role)
                        _record_imp(line_no, pkg_spec, sdk_variant, api_gen, orig)
                if not any(_symbol_allowed(o, pkg_role) for o, _ in pairs):
                    _record_imp(line_no, pkg_spec, sdk_variant, api_gen)
        elif not ns_match:
            _record_imp(line_no, pkg_spec, sdk_variant, api_gen)

    for match in _CJS_REQUIRE_RE.finditer(code):
        lhs = match.group(1).strip()
        pkg_spec = match.group(3)
        info = _classify_pkg(pkg_spec)
        if info is None:
            continue
        sdk_variant, api_gen, pkg_role = info
        line_no = _line_of(code, match.start())
        if lhs.startswith("{") and lhs.endswith("}"):
            pairs = _parse_named_clause(lhs[1:-1], sep=":")
            hit_known = False
            for orig, local in pairs:
                if _symbol_allowed(orig, pkg_role):
                    sym_aliases[local] = _JSSymbolAlias(orig, sdk_variant, api_gen, pkg_role)
                    _record_imp(line_no, pkg_spec, sdk_variant, api_gen, orig)
                    hit_known = True
            if not hit_known:
                _record_imp(line_no, pkg_spec, sdk_variant, api_gen)
        else:
            ns_aliases[lhs] = _JSNamespaceAlias(sdk_variant, api_gen, pkg_role)
            _record_imp(line_no, pkg_spec, sdk_variant, api_gen, "*")

    for match in _DYNAMIC_IMPORT_RE.finditer(code):
        pkg_spec = match.group(2)
        info = _classify_pkg(pkg_spec)
        if info is None:
            continue
        sdk_variant, api_gen, _pkg_role = info
        mcp.js_ts_dynamic_count += 1
        _record_imp(_line_of(code, match.start()), pkg_spec, sdk_variant, api_gen)

    if not matched_any_import or (not sym_aliases and not ns_aliases):
        return True

    shadowed = {m.group(1) for m in _LOCAL_SHADOW_RE.finditer(code)}
    server_vars: dict[str, tuple[str, str]] = {}
    client_vars: dict[str, tuple[str, str]] = {}
    assigned_offsets: set[int] = set()

    def _emit_ctor(
        line_no: int, sym: str, sdk_variant: str, api_gen: str, var_name: str | None
    ) -> None:
        if sym in _SERVER_CLASSES:
            mcp.server_count += 1
            if var_name:
                server_vars[var_name] = (sdk_variant, api_gen)
            add_active(
                make_line_evidence(
                    file,
                    line_number=line_no,
                    snippet=None,
                    collector="agent_detector",
                    status=EvidenceStatus.SOURCE_CONFIRMED,
                    confidence=0.93,
                    details={
                        "framework": "mcp",
                        "detection_method": "js_ts_init",
                        "evidence_kind": "mcp_server_init",
                        "role": "server",
                        "sdk_variant": sdk_variant,
                        "api_generation": api_gen,
                        "symbol": sym,
                    },
                ),
                f"js_mcp_server_init:{sym}",
            )
        elif sym in _CLIENT_CLASSES:
            mcp.client_count += 1
            if var_name:
                client_vars[var_name] = (sdk_variant, api_gen)
            add_active(
                make_line_evidence(
                    file,
                    line_number=line_no,
                    snippet=None,
                    collector="agent_detector",
                    status=EvidenceStatus.SOURCE_CONFIRMED,
                    confidence=0.93,
                    details={
                        "framework": "mcp",
                        "detection_method": "js_ts_init",
                        "evidence_kind": "mcp_client_init",
                        "role": "client",
                        "sdk_variant": sdk_variant,
                        "api_generation": api_gen,
                        "symbol": sym,
                    },
                ),
                f"js_mcp_client_init:{sym}",
            )
        elif sym in _TRANSPORTS:
            transport, role = _TRANSPORTS[sym]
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
                    confidence=0.93,
                    details={
                        "framework": "mcp",
                        "detection_method": "js_ts_transport",
                        "evidence_kind": "mcp_transport_init",
                        "role": role,
                        "sdk_variant": sdk_variant,
                        "api_generation": api_gen,
                        "symbol": sym,
                        "transport": transport,
                    },
                ),
                f"js_mcp_transport:{sym}",
            )

    for m in _NEW_VAR_RE.finditer(code):
        var_name, callee = m.group(1), m.group(2)
        resolved = _resolve_ctor(callee, sym_aliases, ns_aliases, shadowed)
        if resolved is None:
            continue
        sym, sdk_variant, api_gen, _role = resolved
        new_kw_match = re.search(r"\bnew\s+", code[m.start() : m.end()])
        if new_kw_match is not None:
            assigned_offsets.add(m.start() + new_kw_match.start())
        _emit_ctor(_line_of(code, m.start()), sym, sdk_variant, api_gen, var_name)

    for m in _NEW_BARE_RE.finditer(code):
        if m.start() in assigned_offsets:
            continue
        callee = m.group(1)
        resolved = _resolve_ctor(callee, sym_aliases, ns_aliases, shadowed)
        if resolved is None:
            continue
        sym, sdk_variant, api_gen, _role = resolved
        _emit_ctor(_line_of(code, m.start()), sym, sdk_variant, api_gen, None)

    for m in _METHOD_CALL_RE.finditer(code):
        var_name, method = m.group(1), m.group(2)
        line_no = _line_of(code, m.start())
        if var_name in server_vars and method in _SERVER_METHODS:
            sdk_variant, api_gen = server_vars[var_name]
            cap_kind = _SERVER_METHODS[method]
            if cap_kind == "tool":
                mcp.tool_registration_count += 1
                mcp.handler_kinds.add("tool")
            elif cap_kind == "resource":
                mcp.resource_registration_count += 1
                mcp.handler_kinds.add("resource")
            elif cap_kind == "prompt":
                mcp.prompt_registration_count += 1
                mcp.handler_kinds.add("prompt")
            elif cap_kind == "handler":
                mcp.server_handler_count += 1
                mcp.handler_kinds.add(method)
            add_active(
                make_line_evidence(
                    file,
                    line_number=line_no,
                    snippet=None,
                    collector="agent_detector",
                    status=EvidenceStatus.SOURCE_CONFIRMED,
                    confidence=0.92,
                    details={
                        "framework": "mcp",
                        "detection_method": "js_ts_call",
                        "evidence_kind": f"mcp_server_{cap_kind}",
                        "role": "server",
                        "sdk_variant": sdk_variant,
                        "api_generation": api_gen,
                        "method": method,
                    },
                ),
                f"js_mcp_server_call:{method}",
            )
        elif var_name in client_vars and method in _CLIENT_METHODS:
            sdk_variant, api_gen = client_vars[var_name]
            mcp.client_call_count += 1
            add_active(
                make_line_evidence(
                    file,
                    line_number=line_no,
                    snippet=None,
                    collector="agent_detector",
                    status=EvidenceStatus.SOURCE_CONFIRMED,
                    confidence=0.92,
                    details={
                        "framework": "mcp",
                        "detection_method": "js_ts_call",
                        "evidence_kind": "mcp_client_call",
                        "role": "client",
                        "sdk_variant": sdk_variant,
                        "api_generation": api_gen,
                        "method": method,
                    },
                ),
                f"js_mcp_client_call:{method}",
            )

    return True
