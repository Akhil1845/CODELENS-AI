"""Outbound API client and external integration discovery (Python AST + JS/TS static).

Strictly separates outbound client usage from server frameworks.
Never makes network calls, captures authorization headers, query strings,
credentials, request bodies, or response payloads.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from intelligence.detectors.pattern_matcher import _filter_non_python_lines
from intelligence.discovery.agents.scope import _SECRET_LIKE_LITERAL_RE, dotted_name
from intelligence.evidence.collector import (
    format_evidence_source,
    make_line_evidence,
    normalize_line_number,
)
from intelligence.repository.scanner import ScannedFile
from intelligence.scanners.manifest_parser import DeclaredDependency, normalize_package_name
from shared.enums import EvidenceStatus
from shared.schemas import EvidenceItem, TechnologyMatch

_JS_TS_EXTS: frozenset[str] = frozenset({".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts"})
_HTTP_VERBS: frozenset[str] = frozenset({"get", "post", "put", "patch", "delete", "head", "options", "request"})
_MAX_HOSTS = 20
_MAX_SITES = 12


@dataclass
class ClientRecord:
    """Bounded summary for one outbound API client technology."""

    client_id: str
    display_name: str
    ecosystem: str
    call_count: int = 0
    static_target_count: int = 0
    dynamic_target_count: int = 0
    http_methods: set[str] = field(default_factory=set)
    hosts: set[str] = field(default_factory=set)
    hosts_truncated: bool = False
    source_files: set[str] = field(default_factory=set)
    active_evidence: list[EvidenceItem] = field(default_factory=list)
    import_evidence: list[EvidenceItem] = field(default_factory=list)
    config_evidence: list[EvidenceItem] = field(default_factory=list)


_CLIENT_SPECS: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "requests": ("Requests HTTP Client", "python", ("requests",)),
    "httpx": ("HTTPX Client", "python", ("httpx",)),
    "aiohttp_client": ("aiohttp ClientSession", "python", ("aiohttp",)),
    "urllib_client": ("urllib HTTP Client", "python", ()),
    "grpc_py": ("gRPC Client (Python)", "python", ("grpcio",)),
    "graphql_py": ("GraphQL Client (Python)", "python", ("gql",)),
    "fetch": ("Fetch API Client", "npm", ()),
    "axios": ("Axios HTTP Client", "npm", ("axios",)),
    "ky": ("Ky HTTP Client", "npm", ("ky",)),
    "node_http": ("Node HTTP/HTTPS Client", "npm", ()),
    "graphql_js": ("GraphQL Client (JS/TS)", "npm", ("graphql-request", "@apollo/client", "urql")),
    "grpc_js": ("gRPC Client (JS/TS)", "npm", ("@grpc/grpc-js",)),
}


def sanitize_url_host(raw_url: str) -> str | None:
    """Extract only safe ``host`` (no userinfo, path, query, fragment, or secrets)."""
    try:
        parts = urlsplit(raw_url.strip())
    except ValueError:
        return None
    if parts.scheme.lower() not in {"http", "https", "ws", "wss", "grpc", "grpcs"}:
        return None
    host = parts.hostname.lower() if parts.hostname else None
    if not host or len(host) > 120 or _SECRET_LIKE_LITERAL_RE.search(host):
        return None
    return host


def _record_target(rec: ClientRecord, raw_url: str | None) -> None:
    if raw_url is None:
        rec.dynamic_target_count += 1
        return
    host = sanitize_url_host(raw_url)
    if host is None:
        rec.dynamic_target_count += 1
        return
    rec.static_target_count += 1
    if host in rec.hosts:
        return
    if len(rec.hosts) < _MAX_HOSTS:
        rec.hosts.add(host)
    else:
        rec.hosts_truncated = True


def _analyze_python_clients(file: ScannedFile, records: dict[str, ClientRecord]) -> None:
    if not isinstance(file.content, str):
        return
    try:
        tree = ast.parse(file.content, filename=file.relative_path)
    except (SyntaxError, ValueError, TypeError):
        return

    mod_map: dict[str, str] = {}
    sym_map: dict[str, tuple[str, str]] = {}

    for node in ast.walk(tree):
        ln = normalize_line_number(getattr(node, "lineno", None))
        if isinstance(node, ast.Import):
            for al in node.names:
                bound = al.asname or al.name
                cid: str | None = None
                if al.name == "requests":
                    cid = "requests"
                elif al.name == "httpx":
                    cid = "httpx"
                elif al.name == "aiohttp":
                    cid = "aiohttp_client"
                elif al.name in {"urllib.request", "urllib"}:
                    cid = "urllib_client"
                elif al.name == "grpc" or al.name.startswith("grpc."):
                    cid = "grpc_py"
                elif al.name == "gql" or al.name.startswith("gql."):
                    cid = "graphql_py"
                if cid:
                    mod_map[bound] = cid
                    rec = records[cid]
                    rec.source_files.add(file.relative_path)
                    if len(rec.import_evidence) < 3:
                        rec.import_evidence.append(
                            make_line_evidence(
                                file,
                                line_number=ln,
                                snippet=None,
                                collector="api_client_detector",
                                status=EvidenceStatus.INFERRED,
                                confidence=0.8,
                                details={"client": cid, "detection_method": "python_ast_import", "module": al.name},
                            )
                        )
        elif isinstance(node, ast.ImportFrom) and (node.level or 0) == 0 and node.module:
            mod = node.module
            for al in node.names:
                if al.name == "*":
                    continue
                bound = al.asname or al.name
                cid = None
                if mod == "requests" and al.name in _HTTP_VERBS | {"Session"}:
                    cid = "requests"
                elif mod == "httpx" and al.name in _HTTP_VERBS | {"Client", "AsyncClient"}:
                    cid = "httpx"
                elif mod == "aiohttp" and al.name == "ClientSession":
                    cid = "aiohttp_client"
                elif mod == "urllib.request" and al.name in {"urlopen", "Request"}:
                    cid = "urllib_client"
                elif (mod == "grpc" or mod.startswith("grpc.")) and al.name in {"insecure_channel", "secure_channel", "aio"}:
                    cid = "grpc_py"
                elif (mod == "gql" or mod.startswith("gql.")) and al.name in {"Client", "gql"}:
                    cid = "graphql_py"
                if cid:
                    sym_map[bound] = (cid, al.name)
                    rec = records[cid]
                    rec.source_files.add(file.relative_path)
                    if len(rec.import_evidence) < 3:
                        rec.import_evidence.append(
                            make_line_evidence(
                                file,
                                line_number=ln,
                                snippet=None,
                                collector="api_client_detector",
                                status=EvidenceStatus.INFERRED,
                                confidence=0.8,
                                details={"client": cid, "detection_method": "python_ast_import", "module": mod, "symbol": al.name},
                            )
                        )

    if not mod_map and not sym_map:
        return

    client_vars: dict[str, str] = {}

    def _emit(cid: str, ln: int | None, method: str | None, url_arg: ast.expr | None) -> None:
        rec = records[cid]
        rec.call_count += 1
        rec.source_files.add(file.relative_path)
        if method and method.lower() in _HTTP_VERBS:
            rec.http_methods.add(method.upper())
        raw_url = url_arg.value if (isinstance(url_arg, ast.Constant) and isinstance(url_arg.value, str)) else None
        _record_target(rec, raw_url)
        if len(rec.active_evidence) < _MAX_SITES:
            rec.active_evidence.append(
                make_line_evidence(
                    file,
                    line_number=ln,
                    snippet=None,
                    collector="api_client_detector",
                    status=EvidenceStatus.SOURCE_CONFIRMED,
                    confidence=0.93,
                    details={
                        "client": cid,
                        "detection_method": "python_ast_call",
                        "http_method": method.upper() if method and method.lower() in _HTTP_VERBS else None,
                        "host": sanitize_url_host(raw_url) if raw_url else None,
                        "target_dynamic": raw_url is None or sanitize_url_host(raw_url) is None,
                    },
                )
            )

    def _visit(node: ast.AST) -> None:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
            callee = dotted_name(node.value.func)
            cid = _match_ctor(callee) if callee else None
            if cid:
                for t in node.targets:
                    tname = dotted_name(t)
                    if tname:
                        client_vars[tname] = cid
        elif isinstance(node, (ast.With, ast.AsyncWith)):
            for item in node.items:
                if isinstance(item.context_expr, ast.Call) and item.optional_vars is not None:
                    callee = dotted_name(item.context_expr.func)
                    cid = _match_ctor(callee) if callee else None
                    tname = dotted_name(item.optional_vars)
                    if cid and tname:
                        client_vars[tname] = cid
        elif isinstance(node, ast.Call):
            callee = dotted_name(node.func)
            if callee:
                ln = normalize_line_number(node.lineno)
                if callee in sym_map:
                    cid, sym = sym_map[callee]
                    if sym in _HTTP_VERBS or sym in {"urlopen", "Request", "insecure_channel", "secure_channel", "gql"}:
                        _emit(cid, ln, sym if sym in _HTTP_VERBS else None, node.args[0] if node.args else None)
                    elif sym in {"Session", "Client", "AsyncClient", "ClientSession"}:
                        _emit(cid, ln, None, node.args[0] if node.args else None)
                elif "." in callee:
                    recv, method = callee.rsplit(".", 1)
                    if recv in mod_map:
                        cid = mod_map[recv]
                        if (
                            (cid in {"requests", "httpx"} and method in _HTTP_VERBS | {"Session", "Client", "AsyncClient"})
                            or (cid == "aiohttp_client" and method == "ClientSession")
                            or (cid == "urllib_client" and method in {"urlopen", "Request"})
                            or (cid == "grpc_py" and method in {"insecure_channel", "secure_channel"})
                            or (cid == "graphql_py" and method in {"Client", "gql"})
                        ):
                            _emit(cid, ln, method if method in _HTTP_VERBS else None, node.args[0] if node.args else None)
                    elif recv in client_vars and (method in _HTTP_VERBS or method == "execute"):
                        url_idx = 1 if method == "request" and len(node.args) >= 2 else 0
                        req_method: str | None = method
                        if method == "request" and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                            req_method = node.args[0].value
                        _emit(
                            client_vars[recv],
                            ln,
                            req_method if req_method in _HTTP_VERBS else None,
                            node.args[url_idx] if len(node.args) > url_idx else None,
                        )
                    elif recv.endswith(".request") and recv.split(".", 1)[0] in mod_map and mod_map[recv.split(".", 1)[0]] == "urllib_client":
                        if method in {"urlopen", "Request"}:
                            _emit("urllib_client", ln, None, node.args[0] if node.args else None)
        for child in ast.iter_child_nodes(node):
            _visit(child)

    def _match_ctor(callee: str) -> str | None:
        if callee in sym_map and sym_map[callee][1] in {"Session", "Client", "AsyncClient", "ClientSession"}:
            return sym_map[callee][0]
        if "." in callee:
            recv, sym = callee.rsplit(".", 1)
            if recv in mod_map and sym in {"Session", "Client", "AsyncClient", "ClientSession"}:
                return mod_map[recv]
        return None

    _visit(tree)


_JS_FETCH_RE = re.compile(r"""\bfetch\s*\(\s*(?:(['"])([^'"]+)\1|([^,)\s]+))""")
_JS_CLIENT_CALL_RE = re.compile(
    r"""\b([A-Za-z_$][A-Za-z0-9_$]*)\s*\.\s*(get|post|put|patch|delete|head|options|request)\s*\(\s*(?:(['"])([^'"]+)\3)?"""
)
_JS_IMPORT_RE = re.compile(
    r"""\bimport\s+(?:(type)\s+)?([A-Za-z0-9_${},\s*]+?)\s+from\s+(['"])([^'"\s]+)\3"""
)
_JS_REQ_RE = re.compile(
    r"""\b(?:const|let|var)\s+(\{[^};]+\}|[A-Za-z_$][A-Za-z0-9_$]*)\s*=\s*require\s*\(\s*(['"])([^'"\s]+)\2\s*\)"""
)
_JS_GQL_CALL_RE = re.compile(r"""\b(request|useQuery|useMutation)\s*\(\s*(?:(['"])([^'"]+)\2)?""")
_JS_GRPC_INIT_RE = re.compile(r"""\bnew\s+([A-Za-z_$][A-Za-z0-9_$.]*)\s*\(""")


def _analyze_jsts_clients(file: ScannedFile, records: dict[str, ClientRecord]) -> None:
    ext = file.extension.lower()
    if ext not in _JS_TS_EXTS or not isinstance(file.content, str):
        return
    norm_ext = ".js" if ext in {".mjs", ".cjs"} else (".ts" if ext in {".mts", ".cts"} else ext)
    code = "\n".join(_filter_non_python_lines(norm_ext, file.content.splitlines()))

    alias_to_cid: dict[str, str] = {}
    for m in _JS_IMPORT_RE.finditer(code):
        if m.group(1):
            continue
        clause, pkg = m.group(2), m.group(4)
        cid = _match_js_client_pkg(pkg)
        if not cid:
            continue
        ln = code.count("\n", 0, m.start()) + 1
        rec = records[cid]
        rec.source_files.add(file.relative_path)
        if len(rec.import_evidence) < 3:
            rec.import_evidence.append(
                make_line_evidence(
                    file,
                    line_number=ln,
                    snippet=None,
                    collector="api_client_detector",
                    status=EvidenceStatus.INFERRED,
                    confidence=0.8,
                    details={"client": cid, "detection_method": "js_ts_import", "module": pkg},
                )
            )
        named = re.search(r"\{([^}]*)\}", clause)
        if named:
            for item in named.group(1).split(","):
                item = item.strip()
                if not item or re.match(r"^type\s+", item):
                    continue
                local = re.split(r"\s+as\s+", item, maxsplit=1)[-1].strip()
                if local:
                    alias_to_cid[local] = cid
        else:
            local = re.sub(r"^\*\s+as\s+", "", clause).strip().split(",")[0].strip()
            if re.fullmatch(r"[A-Za-z_$][A-Za-z0-9_$]*", local):
                alias_to_cid[local] = cid

    for m in _JS_REQ_RE.finditer(code):
        lhs, pkg = m.group(1).strip(), m.group(3)
        cid = _match_js_client_pkg(pkg)
        if not cid:
            continue
        ln = code.count("\n", 0, m.start()) + 1
        rec = records[cid]
        rec.source_files.add(file.relative_path)
        if len(rec.import_evidence) < 3:
            rec.import_evidence.append(
                make_line_evidence(
                    file,
                    line_number=ln,
                    snippet=None,
                    collector="api_client_detector",
                    status=EvidenceStatus.INFERRED,
                    confidence=0.8,
                    details={"client": cid, "detection_method": "js_ts_require", "module": pkg},
                )
            )
        if lhs.startswith("{") and lhs.endswith("}"):
            for raw in lhs[1:-1].split(","):
                local = raw.split(":", 1)[-1].strip()
                if local:
                    alias_to_cid[local] = cid
        else:
            alias_to_cid[lhs] = cid

    # Native fetch()
    for m in _JS_FETCH_RE.finditer(code):
        raw_url = m.group(2)
        ln = code.count("\n", 0, m.start()) + 1
        rec = records["fetch"]
        rec.call_count += 1
        rec.source_files.add(file.relative_path)
        _record_target(rec, raw_url)
        if len(rec.active_evidence) < _MAX_SITES:
            rec.active_evidence.append(
                make_line_evidence(
                    file,
                    line_number=ln,
                    snippet=None,
                    collector="api_client_detector",
                    status=EvidenceStatus.SOURCE_CONFIRMED,
                    confidence=0.88,
                    details={
                        "client": "fetch",
                        "detection_method": "js_ts_call",
                        "host": sanitize_url_host(raw_url) if raw_url else None,
                        "target_dynamic": raw_url is None or sanitize_url_host(raw_url) is None,
                    },
                )
            )

    for m in _JS_CLIENT_CALL_RE.finditer(code):
        recv, method, raw_url = m.group(1), m.group(2), m.group(4)
        cid = alias_to_cid.get(recv)
        if cid not in {"axios", "ky", "node_http"}:
            continue
        ln = code.count("\n", 0, m.start()) + 1
        rec = records[cid]
        rec.call_count += 1
        rec.http_methods.add(method.upper())
        _record_target(rec, raw_url)
        if len(rec.active_evidence) < _MAX_SITES:
            rec.active_evidence.append(
                make_line_evidence(
                    file,
                    line_number=ln,
                    snippet=None,
                    collector="api_client_detector",
                    status=EvidenceStatus.SOURCE_CONFIRMED,
                    confidence=0.92,
                    details={
                        "client": cid,
                        "detection_method": "js_ts_call",
                        "http_method": method.upper(),
                        "host": sanitize_url_host(raw_url) if raw_url else None,
                        "target_dynamic": raw_url is None or sanitize_url_host(raw_url) is None,
                    },
                )
            )

    if any(c == "graphql_js" for c in alias_to_cid.values()):
        for m in _JS_GQL_CALL_RE.finditer(code):
            fn_name = m.group(1)
            if alias_to_cid.get(fn_name) == "graphql_js":
                rec = records["graphql_js"]
                rec.call_count += 1
                _record_target(rec, m.group(3))
                if len(rec.active_evidence) < _MAX_SITES:
                    rec.active_evidence.append(
                        make_line_evidence(
                            file,
                            line_number=code.count("\n", 0, m.start()) + 1,
                            snippet=None,
                            collector="api_client_detector",
                            status=EvidenceStatus.SOURCE_CONFIRMED,
                            confidence=0.9,
                            details={"client": "graphql_js", "detection_method": "js_ts_call"},
                        )
                    )

    if any(c == "grpc_js" for c in alias_to_cid.values()):
        for m in _JS_GRPC_INIT_RE.finditer(code):
            callee = m.group(1)
            if callee.split(".", 1)[0] in alias_to_cid and alias_to_cid[callee.split(".", 1)[0]] == "grpc_js":
                rec = records["grpc_js"]
                rec.call_count += 1
                rec.dynamic_target_count += 1
                if len(rec.active_evidence) < _MAX_SITES:
                    rec.active_evidence.append(
                        make_line_evidence(
                            file,
                            line_number=code.count("\n", 0, m.start()) + 1,
                            snippet=None,
                            collector="api_client_detector",
                            status=EvidenceStatus.SOURCE_CONFIRMED,
                            confidence=0.9,
                            details={"client": "grpc_js", "detection_method": "js_ts_init"},
                        )
                    )


def _match_js_client_pkg(pkg: str) -> str | None:
    if pkg == "axios":
        return "axios"
    if pkg == "ky":
        return "ky"
    if pkg in {"http", "https", "node:http", "node:https"}:
        return "node_http"
    if pkg in {"graphql-request", "@apollo/client", "urql"}:
        return "graphql_js"
    if pkg == "@grpc/grpc-js":
        return "grpc_js"
    return None


def discover_api_clients(
    files: list[ScannedFile],
    deps: list[DeclaredDependency],
) -> tuple[list[TechnologyMatch], list[ClientRecord]]:
    """Return outbound API client ``TechnologyMatch`` items and raw records."""
    records: dict[str, ClientRecord] = {
        cid: ClientRecord(client_id=cid, display_name=disp, ecosystem=eco)
        for cid, (disp, eco, _deps) in _CLIENT_SPECS.items()
    }

    for f in files:
        if not f.is_readable or f.scan_status != "scanned":
            continue
        if f.extension.lower() == ".py":
            _analyze_python_clients(f, records)
        elif f.extension.lower() in _JS_TS_EXTS:
            _analyze_jsts_clients(f, records)

    for dep in deps:
        norm = dep.normalized_name or normalize_package_name(dep.name, dep.ecosystem)
        for cid, (_disp, eco, dep_names) in _CLIENT_SPECS.items():
            if not dep_names or dep.ecosystem not in {eco, "unknown"}:
                continue
            if norm in dep_names or dep.name.strip().lower() in dep_names:
                rec = records[cid]
                ln = normalize_line_number(dep.line_number)
                if len(rec.config_evidence) < 3:
                    rec.config_evidence.append(
                        EvidenceItem(
                            source=format_evidence_source(dep.manifest_file, ln),
                            file_path=dep.manifest_file,
                            line_start=ln,
                            line_end=ln,
                            snippet=None,
                            status=EvidenceStatus.CONFIGURATION_CONFIRMED,
                            confidence=0.9,
                            collector="api_client_detector",
                            details={"client": cid, "detection_method": "manifest_dependency", "ecosystem": dep.ecosystem, "normalized_name": norm},
                        )
                    )

    matches: list[TechnologyMatch] = []
    active_records: list[ClientRecord] = []
    for rec in records.values():
        if not (rec.active_evidence or rec.import_evidence or rec.config_evidence):
            continue
        active_records.append(rec)
        if rec.active_evidence:
            status = EvidenceStatus.SOURCE_CONFIRMED
            ev = rec.active_evidence[:6] + rec.import_evidence[:2] + rec.config_evidence[:2]
            note = f"Confirmed outbound {rec.display_name} usage ({rec.call_count} call site(s))."
        elif rec.import_evidence:
            status = EvidenceStatus.INFERRED
            ev = rec.import_evidence[:3] + rec.config_evidence[:2]
            note = f"{rec.display_name} imported without confirmed outbound call site."
        else:
            status = EvidenceStatus.CONFIGURATION_CONFIRMED
            ev = rec.config_evidence[:3]
            note = f"{rec.display_name} declared in manifest without confirmed source usage."
        ev[0] = ev[0].model_copy(
            update={
                "details": {
                    **ev[0].details,
                    "client_id": rec.client_id,
                    "call_count": rec.call_count,
                    "http_methods": sorted(rec.http_methods),
                    "hosts": sorted(rec.hosts),
                    "hosts_truncated": rec.hosts_truncated,
                    "static_target_count": rec.static_target_count,
                    "dynamic_target_count": rec.dynamic_target_count,
                    "source_files": sorted(rec.source_files)[:30],
                    "runtime_verified": False,
                }
            }
        )
        matches.append(
            TechnologyMatch(
                name=rec.display_name,
                category="api_client",
                status=status,
                evidence=ev,
                notes=note,
            )
        )
    return matches, active_records
