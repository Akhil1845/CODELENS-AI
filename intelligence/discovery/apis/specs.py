"""Safe static API specification discovery (OpenAPI 3.x, Swagger 2.0, GraphQL SDL, Protobuf).

Never resolves external ``$ref`` URLs, loads arbitrary YAML tags, copies sample
payloads, or leaks credentials/security tokens. Malformed specs produce safe
parse-error diagnostics for ``AnalysisCoverage`` rather than fabricated matches.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from typing import Any

import yaml

from intelligence.discovery.agents.scope import _SECRET_LIKE_LITERAL_RE
from intelligence.discovery.apis.clients import sanitize_url_host
from intelligence.evidence.collector import sanitize_snippet
from intelligence.repository.scanner import ScannedFile
from shared.enums import EvidenceStatus
from shared.schemas import EvidenceItem, TechnologyMatch

_HTTP_METHODS: frozenset[str] = frozenset(
    {"get", "post", "put", "patch", "delete", "head", "options", "trace"}
)
_SPEC_NAME_HINT_RE = re.compile(r"(?:openapi|swagger|api[-_.]?spec|schema)", re.IGNORECASE)
_GQL_TYPE_RE = re.compile(r"^\s*(?:type|input|interface|union|scalar)\s+([A-Za-z_][A-Za-z0-9_]*)\b", re.MULTILINE)
_GQL_ENUM_RE = re.compile(r"^\s*enum\s+([A-Za-z_][A-Za-z0-9_]*)\b", re.MULTILINE)
_GQL_BLOCK_OP_RE = re.compile(r"\b(?:type|extend\s+type)\s+(Query|Mutation|Subscription)\s*\{([^}]*)\}", re.DOTALL)
_GQL_FIELD_RE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*:")
_PROTO_SYNTAX_RE = re.compile(r"""^\s*syntax\s*=\s*['"](proto[23])['"]\s*;""", re.MULTILINE)
_PROTO_PKG_RE = re.compile(r"""^\s*package\s+([A-Za-z_][A-Za-z0-9_.]*)\s*;""", re.MULTILINE)
_PROTO_SVC_RE = re.compile(r"""\bservice\s+([A-Za-z_][A-Za-z0-9_]*)\s*\{([^}]*)\}""", re.DOTALL)
_PROTO_RPC_RE = re.compile(r"""\brpc\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(""")


def _safe_title(val: Any) -> str | None:
    if not isinstance(val, str):
        return None
    cleaned = val.strip()
    if not cleaned or _SECRET_LIKE_LITERAL_RE.search(cleaned):
        return None
    sanitized = sanitize_snippet(cleaned, max_length=80)
    if not sanitized or "REDACTED" in sanitized:
        return None
    return sanitized


def _parse_openapi_or_swagger(
    file: ScannedFile,
    data: dict[str, Any],
) -> TechnologyMatch | None:
    openapi_ver = data.get("openapi")
    swagger_ver = data.get("swagger")
    if isinstance(openapi_ver, str) and openapi_ver.startswith("3."):
        spec_type = "OpenAPI"
        spec_version = _safe_title(openapi_ver) or "3.x"
    elif isinstance(swagger_ver, str) and swagger_ver.startswith("2."):
        spec_type = "Swagger"
        spec_version = _safe_title(swagger_ver) or "2.0"
    else:
        return None

    info_raw = data.get("info")
    info: dict[str, Any] = info_raw if isinstance(info_raw, dict) else {}
    api_title = _safe_title(info.get("title"))
    api_version = _safe_title(info.get("version"))

    server_hosts: set[str] = set()
    server_count = 0
    if spec_type == "OpenAPI" and isinstance(data.get("servers"), list):
        server_count = len(data["servers"])
        for srv in data["servers"][:20]:
            if isinstance(srv, dict) and isinstance(srv.get("url"), str):
                host = sanitize_url_host(srv["url"])
                if host:
                    server_hosts.add(host)
    elif spec_type == "Swagger" and isinstance(data.get("host"), str):
        server_count = 1
        host_raw = data["host"].strip().lower()
        if host_raw and not _SECRET_LIKE_LITERAL_RE.search(host_raw) and "@" not in host_raw:
            server_hosts.add(host_raw.split(":", 1)[0][:120])

    paths_raw = data.get("paths")
    paths_obj: dict[str, Any] = paths_raw if isinstance(paths_raw, dict) else {}
    op_counts: Counter[str] = Counter()
    for _path_key, path_item in paths_obj.items():
        if not isinstance(path_item, dict):
            continue
        for k in path_item:
            if isinstance(k, str) and k.lower() in _HTTP_METHODS:
                op_counts[k.upper()] += 1

    total_ops = sum(op_counts.values())
    details: dict[str, Any] = {
        "spec_type": spec_type,
        "spec_version": spec_version,
        "api_title": api_title,
        "api_version": api_version,
        "server_count": server_count,
        "server_hosts": sorted(server_hosts),
        "path_count": len(paths_obj),
        "operation_count": total_ops,
        "operations_by_method": dict(sorted(op_counts.items())),
        "detection_method": "api_spec_parse",
        "runtime_verified": False,
    }
    return TechnologyMatch(
        name=f"{spec_type} {spec_version} Specification",
        category="api_spec",
        version=api_version,
        status=EvidenceStatus.CONFIGURATION_CONFIRMED,
        evidence=[
            EvidenceItem(
                source=file.relative_path,
                file_path=file.relative_path,
                line_start=1,
                line_end=min(file.line_count, 20) if file.line_count else None,
                snippet=None,
                status=EvidenceStatus.CONFIGURATION_CONFIRMED,
                confidence=0.95,
                collector="api_spec_detector",
                details=details,
            )
        ],
        notes=f"{spec_type} {spec_version}: {len(paths_obj)} path(s), {total_ops} operation(s).",
    )


def _parse_graphql_sdl(file: ScannedFile) -> tuple[TechnologyMatch | None, bool]:
    text = file.content
    if text.count("{") != text.count("}"):
        return None, False
    # Strip '#' comments line-by-line.
    cleaned = "\n".join(line.split("#", 1)[0] for line in text.splitlines())
    types = _GQL_TYPE_RE.findall(cleaned)
    enums = _GQL_ENUM_RE.findall(cleaned)
    op_counts: dict[str, int] = {"Query": 0, "Mutation": 0, "Subscription": 0}
    for bm in _GQL_BLOCK_OP_RE.finditer(cleaned):
        # Strip parenthesized argument lists so argument types don't count as fields.
        block_no_args = re.sub(r"\([^)]*\)", "", bm.group(2))
        op_counts[bm.group(1)] += len(_GQL_FIELD_RE.findall(block_no_args))
    if not types and not enums and sum(op_counts.values()) == 0:
        return None, False
    details: dict[str, Any] = {
        "spec_type": "GraphQL SDL",
        "type_count": len(types),
        "enum_count": len(enums),
        "query_count": op_counts["Query"],
        "mutation_count": op_counts["Mutation"],
        "subscription_count": op_counts["Subscription"],
        "type_names_preview": sorted(set(types))[:30],
        "detection_method": "graphql_sdl_parse",
        "runtime_verified": False,
    }
    return (
        TechnologyMatch(
            name="GraphQL Schema Specification",
            category="api_spec",
            status=EvidenceStatus.CONFIGURATION_CONFIRMED,
            evidence=[
                EvidenceItem(
                    source=file.relative_path,
                    file_path=file.relative_path,
                    line_start=1,
                    line_end=min(file.line_count, 20) if file.line_count else None,
                    snippet=None,
                    status=EvidenceStatus.CONFIGURATION_CONFIRMED,
                    confidence=0.92,
                    collector="api_spec_detector",
                    details=details,
                )
            ],
            notes=(
                f"GraphQL SDL: {len(types)} type(s), {op_counts['Query']} query(ies), "
                f"{op_counts['Mutation']} mutation(s)."
            ),
        ),
        True,
    )


def _parse_protobuf(file: ScannedFile) -> tuple[TechnologyMatch | None, bool]:
    text = file.content
    if text.count("{") != text.count("}"):
        return None, False
    # Strip // and /* */ comments lightly.
    no_block = re.sub(r"/\*[\s\S]*?\*/", "", text)
    cleaned = "\n".join(line.split("//", 1)[0] for line in no_block.splitlines())
    syn_m = _PROTO_SYNTAX_RE.search(cleaned)
    pkg_m = _PROTO_PKG_RE.search(cleaned)
    svcs: list[str] = []
    rpc_count = 0
    for sm in _PROTO_SVC_RE.finditer(cleaned):
        svcs.append(sm.group(1))
        rpc_count += len(_PROTO_RPC_RE.findall(sm.group(2)))
    if not syn_m and not svcs:
        return None, False
    syntax_ver = syn_m.group(1) if syn_m else "proto2"
    details: dict[str, Any] = {
        "spec_type": "Protobuf",
        "syntax": syntax_ver,
        "package": pkg_m.group(1) if pkg_m else None,
        "service_count": len(svcs),
        "services": svcs[:25],
        "rpc_count": rpc_count,
        "detection_method": "protobuf_parse",
        "runtime_verified": False,
    }
    return (
        TechnologyMatch(
            name="Protobuf API Specification",
            category="api_spec",
            version=syntax_ver,
            status=EvidenceStatus.CONFIGURATION_CONFIRMED,
            evidence=[
                EvidenceItem(
                    source=file.relative_path,
                    file_path=file.relative_path,
                    line_start=1,
                    line_end=min(file.line_count, 20) if file.line_count else None,
                    snippet=None,
                    status=EvidenceStatus.CONFIGURATION_CONFIRMED,
                    confidence=0.92,
                    collector="api_spec_detector",
                    details=details,
                )
            ],
            notes=f"Protobuf ({syntax_ver}): {len(svcs)} service(s), {rpc_count} RPC(s).",
        ),
        True,
    )


def discover_api_specs(
    files: list[ScannedFile],
) -> tuple[list[TechnologyMatch], int, list[str]]:
    """Return ``(spec_matches, spec_parse_errors, spec_error_files)``."""
    matches: list[TechnologyMatch] = []
    parse_errors = 0
    error_files: list[str] = []

    for f in files:
        if not f.is_readable or f.scan_status != "scanned" or not isinstance(f.content, str):
            continue
        ext = f.extension.lower()
        name = f.filename.lower() or f.relative_path.lower().rsplit("/", 1)[-1]

        if ext in {".graphql", ".gql"}:
            m, ok = _parse_graphql_sdl(f)
            if not ok:
                parse_errors += 1
                if len(error_files) < 20:
                    error_files.append(f.relative_path)
            elif m is not None:
                matches.append(m)
            continue

        if ext == ".proto":
            m, ok = _parse_protobuf(f)
            if not ok:
                parse_errors += 1
                if len(error_files) < 20:
                    error_files.append(f.relative_path)
            elif m is not None:
                matches.append(m)
            continue

        if ext in {".json", ".yaml", ".yml"}:
            is_spec_named = bool(_SPEC_NAME_HINT_RE.search(name))
            quick_has_key = ('"openapi"' in f.content or '"swagger"' in f.content or "openapi:" in f.content or "swagger:" in f.content)
            if not is_spec_named and not quick_has_key:
                continue
            try:
                raw_obj = json.loads(f.content) if ext == ".json" else yaml.safe_load(f.content)
            except (json.JSONDecodeError, yaml.YAMLError, ValueError, TypeError):
                if is_spec_named:
                    parse_errors += 1
                    if len(error_files) < 20:
                        error_files.append(f.relative_path)
                continue
            if not isinstance(raw_obj, dict):
                continue
            spec_match = _parse_openapi_or_swagger(f, raw_obj)
            if spec_match is not None:
                matches.append(spec_match)

    return matches, parse_errors, error_files
