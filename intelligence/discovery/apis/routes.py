"""Verified API framework and HTTP endpoint discovery (Python AST + JS/TS static).

Extracts statically identifiable HTTP routes without executing repository code
or inventing dynamic prefixes. Generic ``.get()``/``.post()``/``.route()`` calls
not bound to a verified framework app, router, blueprint, or controller are ignored.
Never emits raw query strings, request payloads, tokens, or credentials.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field
from typing import Any

from intelligence.detectors.pattern_matcher import _filter_non_python_lines
from intelligence.discovery.agents.scope import dotted_name, safe_static_string
from intelligence.evidence.collector import (
    format_evidence_source,
    make_line_evidence,
    normalize_line_number,
)
from intelligence.repository.scanner import ScannedFile
from intelligence.scanners.manifest_parser import DeclaredDependency, normalize_package_name
from shared.enums import EvidenceStatus
from shared.schemas import EvidenceItem, TechnologyMatch

MAX_ROUTES = 200
_HTTP_METHODS: frozenset[str] = frozenset(
    {"get", "post", "put", "patch", "delete", "head", "options", "websocket", "route", "api_route", "all"}
)
_JS_TS_EXTS: frozenset[str] = frozenset({".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts"})
_API_VERSION_RE = re.compile(r"(?:^|/)(v\d+(?:\.\d+)?)(?:/|$)", re.IGNORECASE)
_AUTH_NAME_HINT_RE = re.compile(
    r"(?:auth|jwt|oauth|token|bearer|login|permission|role|guard|session|api_?key|current_user|require_)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class RouteRecord:
    """Normalized static metadata for one discovered HTTP or WebSocket route."""

    http_method: str
    path_template: str
    framework: str
    handler_name: str
    file_path: str
    line_start: int | None
    router_or_controller: str | None = None
    api_version: str | None = None
    request_schema_refs: tuple[str, ...] = ()
    response_schema_refs: tuple[str, ...] = ()
    auth_dependencies: tuple[str, ...] = ()
    is_dynamic: bool = False
    prefix_resolved: bool = True
    raw_prefix: str | None = None


@dataclass
class FrameworkObs:
    """Accumulated verified API-framework evidence."""

    display_name: str
    ecosystem: str
    active_evidence: list[EvidenceItem] = field(default_factory=list)
    import_evidence: list[EvidenceItem] = field(default_factory=list)
    config_evidence: list[EvidenceItem] = field(default_factory=list)
    route_count: int = 0
    dynamic_route_count: int = 0
    source_files: set[str] = field(default_factory=set)
    seen_keys: set[tuple[str | None, int | None, str]] = field(default_factory=set)

    def add_ev(self, bucket: list[EvidenceItem], ev: EvidenceItem, limit: int, kind: str) -> None:
        key = (ev.file_path, ev.line_start, kind)
        if key in self.seen_keys or len(bucket) >= limit:
            return
        self.seen_keys.add(key)
        bucket.append(ev)


_PY_FRAMEWORK_SPECS: dict[str, tuple[str, tuple[str, ...]]] = {
    "fastapi": ("FastAPI", ("fastapi",)),
    "flask": ("Flask", ("flask",)),
    "django": ("Django", ("django",)),
    "drf": ("Django REST Framework", ("djangorestframework",)),
    "starlette": ("Starlette", ("starlette",)),
    "litestar": ("Litestar", ("litestar",)),
    "sanic": ("Sanic", ("sanic",)),
    "aiohttp_web": ("aiohttp web", ("aiohttp",)),
    "falcon": ("Falcon", ("falcon",)),
}

_JS_FRAMEWORK_SPECS: dict[str, tuple[str, tuple[str, ...]]] = {
    "express": ("Express", ("express",)),
    "nestjs": ("NestJS", ("@nestjs/core", "@nestjs/common")),
    "fastify": ("Fastify", ("fastify",)),
    "koa": ("Koa", ("koa", "@koa/router")),
    "hono": ("Hono", ("hono",)),
    "nextjs": ("Next.js", ("next",)),
    "nuxt": ("Nuxt", ("nuxt",)),
}


def _extract_api_version(path: str) -> str | None:
    m = _API_VERSION_RE.search(path)
    return m.group(1).lower() if m else None


def _join_route_path(prefix: str, path: str) -> str:
    p1 = prefix.strip()
    p2 = path.strip()
    if not p1:
        return p2 or "/"
    if not p2 or p2 == "/":
        return p1 if p1.startswith("/") else f"/{p1}"
    joined = f"{p1.rstrip('/')}/{p2.lstrip('/')}"
    return joined if joined.startswith("/") else f"/{joined}"


def _clean_path_no_query(path: str) -> str:
    return path.split("?", 1)[0].split("#", 1)[0].strip()


def _extract_type_name(node: ast.expr | None) -> str | None:
    if node is None:
        return None
    name = dotted_name(node)
    if name:
        return name
    if isinstance(node, ast.Subscript):
        return dotted_name(node.value)
    return None


def _extract_depends_names(node: ast.AST) -> list[str]:
    names: list[str] = []
    for child in ast.walk(node):
        if isinstance(child, ast.Call):
            callee = dotted_name(child.func)
            if callee and callee.rsplit(".", 1)[-1] in {"Depends", "Security"} and child.args:
                dep_name = dotted_name(child.args[0])
                if dep_name and dep_name not in names:
                    names.append(dep_name)
    return names[:12]


def _extract_py_func_schema_and_auth(
    func: ast.FunctionDef | ast.AsyncFunctionDef,
    dec_call: ast.Call | None,
) -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
    req_schemas: list[str] = []
    resp_schemas: list[str] = []
    auth_deps: list[str] = []

    _skip_types = {"str", "int", "float", "bool", "bytes", "None", "dict", "list", "Any", "Request", "Response", "Session", "User"}
    all_args = [*func.args.posonlyargs, *func.args.args, *func.args.kwonlyargs]
    for arg in all_args:
        ann_name = _extract_type_name(arg.annotation)
        if ann_name and ann_name.rsplit(".", 1)[-1] not in _skip_types and len(req_schemas) < 8:
            if ann_name not in req_schemas:
                req_schemas.append(ann_name)

    ret_name = _extract_type_name(func.returns)
    if ret_name and ret_name.rsplit(".", 1)[-1] not in _skip_types:
        resp_schemas.append(ret_name)

    if dec_call is not None:
        for kw in dec_call.keywords:
            if kw.arg == "response_model":
                rm = _extract_type_name(kw.value)
                if rm and rm not in resp_schemas:
                    resp_schemas.append(rm)
            elif kw.arg == "dependencies":
                for d in _extract_depends_names(kw.value):
                    if d not in auth_deps:
                        auth_deps.append(d)

    for default in [*func.args.defaults, *(d for d in func.args.kw_defaults if d is not None)]:
        for d in _extract_depends_names(default):
            if d not in auth_deps:
                auth_deps.append(d)

    for dec in func.decorator_list:
        dname = dotted_name(dec.func if isinstance(dec, ast.Call) else dec)
        if dname and _AUTH_NAME_HINT_RE.search(dname) and dname not in auth_deps:
            auth_deps.append(dname)

    return tuple(req_schemas), tuple(resp_schemas), tuple(auth_deps[:12])


def _extract_kw_str(call: ast.Call, *names: str) -> tuple[str | None, bool]:
    """Return ``(static_value, saw_dynamic)`` for matching keyword args."""
    for kw in call.keywords:
        if kw.arg in names:
            val = safe_static_string(kw.value, max_length=160)
            if val is not None:
                return _clean_path_no_query(val), False
            return None, True
    return None, False


def _match_py_fw_import(mod: str, sym: str | None) -> str | None:
    if mod == "fastapi" or mod.startswith("fastapi."):
        if sym is None or sym in {"FastAPI", "APIRouter"}:
            return "fastapi"
    if mod == "flask" or mod.startswith("flask."):
        if sym is None or sym in {"Flask", "Blueprint"}:
            return "flask"
    if mod == "rest_framework" or mod.startswith("rest_framework."):
        if sym is None or sym in {
            "APIView",
            "GenericAPIView",
            "ViewSet",
            "ModelViewSet",
            "ReadOnlyModelViewSet",
            "DefaultRouter",
            "SimpleRouter",
            "api_view",
        }:
            return "drf"
    if mod == "django" or mod.startswith("django."):
        if sym is None or sym in {"path", "re_path", "include", "View"}:
            return "django"
    if mod == "starlette" or mod.startswith("starlette."):
        if sym is None or sym in {"Starlette", "Route", "WebSocketRoute", "Mount"}:
            return "starlette"
    if mod == "litestar" or mod.startswith("litestar."):
        if sym is None or sym in {"Litestar", "Router", "Controller", "get", "post", "put", "patch", "delete"}:
            return "litestar"
    if mod == "sanic" or mod.startswith("sanic."):
        if sym is None or sym in {"Sanic", "Blueprint"}:
            return "sanic"
    if mod == "aiohttp.web" or mod.startswith("aiohttp.web."):
        if sym is None or sym in {"Application", "RouteTableDef", "get", "post", "put", "patch", "delete", "view"}:
            return "aiohttp_web"
    if mod == "aiohttp" and sym == "web":
        return "aiohttp_web"
    if mod == "falcon" or mod.startswith("falcon."):
        if sym is None or sym in {"App", "API"}:
            return "falcon"
    return None


def _analyze_python_api_file(
    file: ScannedFile,
    fw_obs: dict[str, FrameworkObs],
    routes: list[RouteRecord],
    *,
    mounted_prefixes: dict[str, tuple[str | None, bool]],
    routes_truncated: list[bool],
) -> bool:
    if not isinstance(file.content, str):
        return False
    try:
        tree = ast.parse(file.content, filename=file.relative_path)
    except (SyntaxError, ValueError, TypeError):
        return False

    # Verified alias maps (module -> fw_id, symbol -> (fw_id, orig_symbol)).
    mod_aliases: dict[str, tuple[str, str]] = {}
    sym_aliases: dict[str, tuple[str, str]] = {}
    # Bound app/router/blueprint objects: var_name -> (fw_id, kind, static_prefix, prefix_resolved)
    router_vars: dict[str, tuple[str, str, str, bool]] = {}

    for node in ast.walk(tree):
        line_no = normalize_line_number(getattr(node, "lineno", None))
        if isinstance(node, ast.Import):
            for al in node.names:
                fw_id = _match_py_fw_import(al.name, None)
                if fw_id:
                    bound = al.asname or al.name
                    mod_aliases[bound] = (fw_id, al.name)
                    obs = fw_obs[fw_id]
                    obs.source_files.add(file.relative_path)
                    obs.add_ev(
                        obs.import_evidence,
                        make_line_evidence(
                            file,
                            line_number=line_no,
                            snippet=None,
                            collector="api_framework_detector",
                            status=EvidenceStatus.INFERRED,
                            confidence=0.8,
                            details={"framework": fw_id, "detection_method": "python_ast_import", "module": al.name},
                        ),
                        3,
                        f"imp:{al.name}",
                    )
        elif isinstance(node, ast.ImportFrom) and (node.level or 0) == 0 and node.module:
            for al in node.names:
                if al.name == "*":
                    fw_id = _match_py_fw_import(node.module, None)
                    if fw_id:
                        obs = fw_obs[fw_id]
                        obs.source_files.add(file.relative_path)
                        obs.add_ev(
                            obs.import_evidence,
                            make_line_evidence(
                                file,
                                line_number=line_no,
                                snippet=None,
                                collector="api_framework_detector",
                                status=EvidenceStatus.INFERRED,
                                confidence=0.8,
                                details={"framework": fw_id, "detection_method": "python_ast_import", "module": node.module},
                            ),
                            3,
                            f"imp:{node.module}:*",
                        )
                    continue
                fw_id = _match_py_fw_import(node.module, al.name)
                if fw_id:
                    bound = al.asname or al.name
                    if f"{node.module}.{al.name}" == "aiohttp.web":
                        mod_aliases[bound] = (fw_id, "aiohttp.web")
                    else:
                        sym_aliases[bound] = (fw_id, al.name)
                    obs = fw_obs[fw_id]
                    obs.source_files.add(file.relative_path)
                    obs.add_ev(
                        obs.import_evidence,
                        make_line_evidence(
                            file,
                            line_number=line_no,
                            snippet=None,
                            collector="api_framework_detector",
                            status=EvidenceStatus.INFERRED,
                            confidence=0.8,
                            details={
                                "framework": fw_id,
                                "detection_method": "python_ast_import",
                                "module": node.module,
                                "symbol": al.name,
                            },
                        ),
                        3,
                        f"imp:{node.module}:{al.name}",
                    )

    if not mod_aliases and not sym_aliases:
        return True

    def _resolve_ctor(callee: str) -> tuple[str, str] | None:
        if callee in sym_aliases:
            return sym_aliases[callee]
        for alias, (fw_id, _mod) in mod_aliases.items():
            if callee.startswith(f"{alias}."):
                tail = callee[len(alias) + 1 :]
                if tail in {
                    "FastAPI",
                    "APIRouter",
                    "Flask",
                    "Blueprint",
                    "Starlette",
                    "Litestar",
                    "Router",
                    "Sanic",
                    "Application",
                    "RouteTableDef",
                    "App",
                    "API",
                    "DefaultRouter",
                    "SimpleRouter",
                }:
                    return fw_id, tail
        return None

    def _record_fw_active(fw_id: str, line_no: int | None, kind: str, symbol: str) -> None:
        obs = fw_obs[fw_id]
        obs.source_files.add(file.relative_path)
        obs.add_ev(
            obs.active_evidence,
            make_line_evidence(
                file,
                line_number=line_no,
                snippet=None,
                collector="api_framework_detector",
                status=EvidenceStatus.SOURCE_CONFIRMED,
                confidence=0.95,
                details={"framework": fw_id, "detection_method": kind, "symbol": symbol},
            ),
            8,
            f"{kind}:{symbol}",
        )

    def _add_route(rec: RouteRecord) -> None:
        obs = fw_obs[rec.framework]
        obs.route_count += 1
        if rec.is_dynamic:
            obs.dynamic_route_count += 1
        if len(routes) < MAX_ROUTES:
            routes.append(rec)
        else:
            routes_truncated[0] = True

    # Pre-scan in-file include_router / register_blueprint mounts so mounts placed
    # after route decorators still resolve prefixes accurately.
    deferred_mounts: dict[str, list[tuple[str | None, bool]]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            callee = dotted_name(node.func)
            if callee and "." in callee and node.args:
                _recv, meth = callee.rsplit(".", 1)
                if meth in {"include_router", "register_blueprint"}:
                    child_nm = dotted_name(node.args[0])
                    mp, mdyn = _extract_kw_str(node, "prefix", "url_prefix")
                    if child_nm:
                        deferred_mounts.setdefault(child_nm, []).append((mp, not mdyn))

    def _apply_mounts(var_name: str, base_prefix: str, base_ok: bool) -> tuple[str, bool]:
        if var_name not in deferred_mounts:
            return base_prefix, base_ok
        prefix = base_prefix
        ok = base_ok
        for mp, m_ok in deferred_mounts[var_name]:
            if not m_ok or not ok:
                ok = False
            elif mp:
                prefix = _join_route_path(mp, prefix)
        return prefix, ok

    def _walk_body(stmts: list[ast.stmt]) -> None:
        for stmt in stmts:
            if isinstance(stmt, ast.Assign) and isinstance(stmt.value, ast.Call):
                callee = dotted_name(stmt.value.func)
                resolved = _resolve_ctor(callee) if callee else None
                if resolved is not None:
                    fw_id, sym = resolved
                    line_no = normalize_line_number(stmt.lineno)
                    _record_fw_active(fw_id, line_no, "python_ast_init", sym)
                    prefix_val, prefix_dyn = _extract_kw_str(stmt.value, "prefix", "url_prefix", "path")
                    if prefix_val is None and not prefix_dyn and sym == "Blueprint" and len(stmt.value.args) >= 3:
                        raw_p = safe_static_string(stmt.value.args[2], max_length=160)
                        if raw_p is not None:
                            prefix_val = _clean_path_no_query(raw_p)
                        else:
                            prefix_dyn = True
                    prefix = prefix_val or ""
                    resolved_ok = not prefix_dyn
                    for target in stmt.targets:
                        t_name = dotted_name(target)
                        if t_name:
                            eff_prefix, eff_ok = _apply_mounts(t_name, prefix, resolved_ok)
                            router_vars[t_name] = (fw_id, sym, eff_prefix, eff_ok)
            elif isinstance(stmt, ast.Assign) and isinstance(stmt.value, ast.List):
                for target in stmt.targets:
                    if dotted_name(target) == "urlpatterns":
                        _extract_django_urlpatterns(stmt.value)
            elif isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
                call = stmt.value
                callee = dotted_name(call.func)
                if callee and "." in callee:
                    recv, method = callee.rsplit(".", 1)
                    if recv in router_vars:
                        fw_id, _sym, _p, _ok = router_vars[recv]
                        if method in {"include_router", "register_blueprint"} and call.args:
                            child_name = dotted_name(call.args[0])
                            inc_prefix, inc_dyn = _extract_kw_str(call, "prefix", "url_prefix")
                            if child_name:
                                mounted_prefixes[child_name] = (inc_prefix, not inc_dyn)
                        elif method == "add_route" and len(call.args) >= 2 and fw_id == "falcon":
                            route_path = safe_static_string(call.args[0], max_length=160)
                            res_name = dotted_name(call.args[1]) or "resource"
                            _add_route(
                                RouteRecord(
                                    http_method="ANY",
                                    path_template=_clean_path_no_query(route_path or "<dynamic>"),
                                    framework="falcon",
                                    handler_name=res_name,
                                    file_path=file.relative_path,
                                    line_start=normalize_line_number(call.lineno),
                                    router_or_controller=recv,
                                    api_version=_extract_api_version(route_path or ""),
                                    is_dynamic=(route_path is None),
                                    prefix_resolved=(route_path is not None),
                                )
                            )
                        elif method == "register" and fw_id == "drf" and len(call.args) >= 2:
                            rp = safe_static_string(call.args[0], max_length=160)
                            vs = dotted_name(call.args[1]) or "viewset"
                            _add_route(
                                RouteRecord(
                                    http_method="VIEWSET",
                                    path_template=_clean_path_no_query(rp or "<dynamic>"),
                                    framework="drf",
                                    handler_name=vs,
                                    file_path=file.relative_path,
                                    line_start=normalize_line_number(call.lineno),
                                    router_or_controller=recv,
                                    api_version=_extract_api_version(rp or ""),
                                    is_dynamic=(rp is None),
                                    prefix_resolved=(rp is not None),
                                )
                            )
                        elif method == "add_routes" and fw_id == "aiohttp_web" and call.args:
                            _record_fw_active("aiohttp_web", normalize_line_number(call.lineno), "python_ast_call", "add_routes")
            elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                _handle_func_decorators(stmt)
                _walk_body(stmt.body)
            elif isinstance(stmt, ast.ClassDef):
                _handle_class_views(stmt)
                _walk_body(stmt.body)

    def _extract_django_urlpatterns(list_node: ast.List) -> None:
        for elt in list_node.elts:
            if not isinstance(elt, ast.Call):
                continue
            callee = dotted_name(elt.func)
            if not callee:
                continue
            sym_info = sym_aliases.get(callee)
            if sym_info is None:
                continue
            fw_id, sym = sym_info
            if fw_id != "django" or sym not in {"path", "re_path"}:
                continue
            line_no = normalize_line_number(elt.lineno)
            _record_fw_active("django", line_no, "python_ast_route", sym)
            raw_path = safe_static_string(elt.args[0], max_length=160) if elt.args else None
            handler = dotted_name(elt.args[1]) if len(elt.args) >= 2 else None
            if len(elt.args) >= 2 and isinstance(elt.args[1], ast.Call):
                inner_callee = dotted_name(elt.args[1].func)
                if inner_callee:
                    handler = inner_callee
            _add_route(
                RouteRecord(
                    http_method="ANY",
                    path_template=_clean_path_no_query(f"/{raw_path.lstrip('/')}" if raw_path is not None else "<dynamic>"),
                    framework="django",
                    handler_name=handler or "view",
                    file_path=file.relative_path,
                    line_start=line_no,
                    api_version=_extract_api_version(raw_path or ""),
                    is_dynamic=(raw_path is None),
                    prefix_resolved=(raw_path is not None),
                )
            )

    def _handle_class_views(cls: ast.ClassDef) -> None:
        for base in cls.bases:
            bname = dotted_name(base)
            if not bname:
                continue
            b_info = sym_aliases.get(bname)
            if b_info is None and "." in bname:
                for alias, (afw, _amod) in mod_aliases.items():
                    if bname.startswith(f"{alias}."):
                        tail = bname[len(alias) + 1 :].rsplit(".", 1)[-1]
                        if tail in {"APIView", "GenericAPIView", "ViewSet", "ModelViewSet", "ReadOnlyModelViewSet", "Controller", "View"}:
                            b_info = (afw, tail)
                        break
            if b_info is not None:
                fw_id, bsym = b_info
                _record_fw_active(fw_id, normalize_line_number(cls.lineno), "python_ast_subclass", bsym)
                if fw_id == "litestar" and bsym == "Controller":
                    ctrl_path = ""
                    ctrl_ok = True
                    for item in cls.body:
                        if isinstance(item, ast.Assign) and any(dotted_name(t) == "path" for t in item.targets):
                            p = safe_static_string(item.value, max_length=160)
                            if p is not None:
                                ctrl_path = _clean_path_no_query(p)
                            else:
                                ctrl_ok = False
                    for item in cls.body:
                        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                            _handle_func_decorators(item, controller_name=cls.name, controller_prefix=ctrl_path, controller_prefix_ok=ctrl_ok)

    def _handle_func_decorators(
        func: ast.FunctionDef | ast.AsyncFunctionDef,
        *,
        controller_name: str | None = None,
        controller_prefix: str = "",
        controller_prefix_ok: bool = True,
    ) -> None:
        for dec in func.decorator_list:
            dec_call = dec if isinstance(dec, ast.Call) else None
            target = dec_call.func if dec_call is not None else dec
            dname = dotted_name(target)
            if not dname:
                continue
            line_no = normalize_line_number(getattr(dec, "lineno", None))

            # Direct symbol decorator: @get("/x") in Litestar/aiohttp.web or @api_view(["GET"]) in DRF
            if dname in sym_aliases:
                fw_id, sym = sym_aliases[dname]
                if fw_id == "drf" and sym == "api_view":
                    _record_fw_active("drf", line_no, "python_ast_decorator", sym)
                    methods: list[str] = ["ANY"]
                    if dec_call and dec_call.args and isinstance(dec_call.args[0], (ast.List, ast.Tuple)):
                        extracted = [
                            m.upper()
                            for elt in dec_call.args[0].elts
                            if (m := safe_static_string(elt, max_length=16)) is not None
                        ]
                        if extracted:
                            methods = extracted
                    req_s, resp_s, auth_d = _extract_py_func_schema_and_auth(func, dec_call)
                    for m in methods:
                        _add_route(
                            RouteRecord(
                                http_method=m,
                                path_template="<drf_view>",
                                framework="drf",
                                handler_name=func.name,
                                file_path=file.relative_path,
                                line_start=line_no,
                                request_schema_refs=req_s,
                                response_schema_refs=resp_s,
                                auth_dependencies=auth_d,
                                is_dynamic=True,
                                prefix_resolved=False,
                            )
                        )
                elif fw_id == "litestar" and sym in _HTTP_METHODS:
                    raw_p = safe_static_string(dec_call.args[0], max_length=160) if (dec_call and dec_call.args) else "/"
                    path_ok = raw_p is not None and controller_prefix_ok
                    full_p = (
                        _join_route_path(controller_prefix, _clean_path_no_query(raw_p))
                        if raw_p is not None
                        else "<dynamic>"
                    )
                    _record_fw_active("litestar", line_no, "python_ast_route", sym)
                    req_s, resp_s, auth_d = _extract_py_func_schema_and_auth(func, dec_call)
                    _add_route(
                        RouteRecord(
                            http_method=sym.upper(),
                            path_template=full_p,
                            framework="litestar",
                            handler_name=func.name,
                            file_path=file.relative_path,
                            line_start=line_no,
                            router_or_controller=controller_name,
                            api_version=_extract_api_version(full_p),
                            request_schema_refs=req_s,
                            response_schema_refs=resp_s,
                            auth_dependencies=auth_d,
                            is_dynamic=not path_ok,
                            prefix_resolved=controller_prefix_ok,
                        )
                    )
                continue

            if "." not in dname:
                continue
            recv, method = dname.rsplit(".", 1)
            if recv not in router_vars or method not in _HTTP_METHODS:
                continue
            fw_id, _sym, prefix, prefix_ok = router_vars[recv]
            if dec_call is None:
                continue
            _record_fw_active(fw_id, line_no, "python_ast_route", method)
            raw_p = safe_static_string(dec_call.args[0], max_length=160) if dec_call.args else None
            path_is_dyn = raw_p is None
            clean_p = _clean_path_no_query(raw_p) if raw_p is not None else "<dynamic>"
            if prefix_ok and not path_is_dyn:
                full_path = _join_route_path(prefix, clean_p)
            else:
                full_path = clean_p

            methods = [method.upper()]
            if method in {"route", "api_route"}:
                extracted_m: list[str] = []
                for kw in dec_call.keywords:
                    if kw.arg == "methods" and isinstance(kw.value, (ast.List, ast.Tuple, ast.Set)):
                        extracted_m = [
                            mv.upper()
                            for elt in kw.value.elts
                            if (mv := safe_static_string(elt, max_length=16)) is not None
                        ]
                methods = extracted_m or ["GET" if fw_id == "flask" else "ANY"]

            req_s, resp_s, auth_d = _extract_py_func_schema_and_auth(func, dec_call)
            for http_m in methods:
                _add_route(
                    RouteRecord(
                        http_method=http_m,
                        path_template=full_path,
                        framework=fw_id,
                        handler_name=func.name,
                        file_path=file.relative_path,
                        line_start=line_no,
                        router_or_controller=recv,
                        api_version=_extract_api_version(full_path),
                        request_schema_refs=req_s,
                        response_schema_refs=resp_s,
                        auth_dependencies=auth_d,
                        is_dynamic=(path_is_dyn or not prefix_ok),
                        prefix_resolved=prefix_ok,
                        raw_prefix=prefix if not prefix_ok and prefix else None,
                    )
                )

    _walk_body(tree.body)

    # Also catch file-level urlpatterns assignments even if nested in simple top-level blocks.
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.List):
            if any(dotted_name(t) == "urlpatterns" for t in node.targets):
                _extract_django_urlpatterns(node.value)
    return True


# --- JS/TS lightweight static route & framework discovery ---
_JS_IMPORT_RE = re.compile(
    r"""\bimport\s+(?:(type)\s+)?([A-Za-z0-9_${},\s*]+?)\s+from\s+(['"])([^'"\s]+)\3"""
)
_JS_REQUIRE_RE = re.compile(
    r"""\b(?:const|let|var)\s+(\{[^};]+\}|[A-Za-z_$][A-Za-z0-9_$]*)\s*=\s*require\s*\(\s*(['"])([^'"\s]+)\2\s*\)"""
)
_JS_INIT_RE = re.compile(
    r"""\b(?:const|let|var)\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*=\s*(?:new\s+)?([A-Za-z_$][A-Za-z0-9_$.]*)\s*\(([^)]*)\)"""
)
_JS_USE_PREFIX_RE = re.compile(
    r"""\b([A-Za-z_$][A-Za-z0-9_$]*)\s*\.\s*use\s*\(\s*(['"])([^'"]+)\2\s*,\s*([A-Za-z_$][A-Za-z0-9_$]*)\s*\)"""
)
_JS_ROUTE_CALL_RE = re.compile(
    r"""\b([A-Za-z_$][A-Za-z0-9_$]*)\s*\.\s*(get|post|put|patch|delete|all|options|head)\s*\(\s*(['"`])([^'"`]+)\3"""
)
_NEST_CTRL_RE = re.compile(r"""@Controller\s*\(\s*(?:(['"])([^'"]*)\1)?\s*\)""")
_NEST_ROUTE_RE = re.compile(
    r"""@(Get|Post|Put|Patch|Delete|All|Options|Head)\s*\(\s*(?:(['"])([^'"]*)\2)?\s*\)\s*(?:async\s+)?([A-Za-z_$][A-Za-z0-9_$]*)?\s*\("""
)
_NEXT_HANDLER_RE = re.compile(r"""\bexport\s+(?:async\s+)?function\s+(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\s*\(""")


def _line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def _match_js_fw(pkg: str) -> str | None:
    if pkg == "express":
        return "express"
    if pkg.startswith("@nestjs/"):
        return "nestjs"
    if pkg == "fastify":
        return "fastify"
    if pkg == "koa" or pkg == "@koa/router":
        return "koa"
    if pkg == "hono" or pkg.startswith("hono/"):
        return "hono"
    if pkg == "next" or pkg.startswith("next/"):
        return "nextjs"
    if pkg == "nuxt" or pkg.startswith("nuxt/"):
        return "nuxt"
    return None


def _analyze_jsts_api_file(
    file: ScannedFile,
    fw_obs: dict[str, FrameworkObs],
    routes: list[RouteRecord],
    routes_truncated: list[bool],
) -> None:
    ext = file.extension.lower()
    if ext not in _JS_TS_EXTS or not isinstance(file.content, str):
        return

    norm_ext = ".js" if ext in {".mjs", ".cjs"} else (".ts" if ext in {".mts", ".cts"} else ext)
    code = "\n".join(_filter_non_python_lines(norm_ext, file.content.splitlines()))
    rel_lower = file.relative_path.replace("\\", "/").lower()

    def _add_route(rec: RouteRecord) -> None:
        obs = fw_obs[rec.framework]
        obs.route_count += 1
        if rec.is_dynamic:
            obs.dynamic_route_count += 1
        if len(routes) < MAX_ROUTES:
            routes.append(rec)
        else:
            routes_truncated[0] = True

    def _record_js_active(fw_id: str, line_no: int, kind: str, symbol: str) -> None:
        obs = fw_obs[fw_id]
        obs.source_files.add(file.relative_path)
        obs.add_ev(
            obs.active_evidence,
            make_line_evidence(
                file,
                line_number=line_no,
                snippet=None,
                collector="api_framework_detector",
                status=EvidenceStatus.SOURCE_CONFIRMED,
                confidence=0.92,
                details={"framework": fw_id, "detection_method": kind, "symbol": symbol},
            ),
            8,
            f"{kind}:{symbol}",
        )

    # Next.js App Router & Pages API routes (file-convention based).
    if "/app/api/" in f"/{rel_lower}" and rel_lower.rsplit("/", 1)[-1].startswith("route."):
        for hm in _NEXT_HANDLER_RE.finditer(code):
            line_no = _line_of(code, hm.start())
            _record_js_active("nextjs", line_no, "nextjs_route_handler", hm.group(1))
            idx = rel_lower.find("app/api/")
            route_seg = rel_lower[idx + 3 :].rsplit("/", 1)[0]
            route_path = f"/{route_seg.lstrip('/')}"
            _add_route(
                RouteRecord(
                    http_method=hm.group(1),
                    path_template=route_path,
                    framework="nextjs",
                    handler_name=hm.group(1),
                    file_path=file.relative_path,
                    line_start=line_no,
                    api_version=_extract_api_version(route_path),
                )
            )
    elif "/pages/api/" in f"/{rel_lower}":
        idx = rel_lower.find("pages/api/")
        route_seg = re.sub(r"\.[a-z]+$", "", rel_lower[idx + 5 :])
        route_path = f"/{route_seg.lstrip('/')}"
        _record_js_active("nextjs", 1, "nextjs_pages_api", route_path)
        _add_route(
            RouteRecord(
                http_method="ANY",
                path_template=route_path,
                framework="nextjs",
                handler_name="default",
                file_path=file.relative_path,
                line_start=1,
                api_version=_extract_api_version(route_path),
            )
        )
    elif "/server/api/" in f"/{rel_lower}" or "/server/routes/" in f"/{rel_lower}":
        marker = "server/api/" if "/server/api/" in f"/{rel_lower}" else "server/routes/"
        idx = rel_lower.find(marker)
        route_seg = re.sub(r"\.[a-z]+$", "", rel_lower[idx + 6 :])
        method = "ANY"
        for suffix in (".get", ".post", ".put", ".patch", ".delete"):
            if route_seg.endswith(suffix):
                method = suffix[1:].upper()
                route_seg = route_seg[: -len(suffix)]
                break
        route_path = f"/{route_seg.lstrip('/')}"
        _record_js_active("nuxt", 1, "nuxt_server_route", route_path)
        _add_route(
            RouteRecord(
                http_method=method,
                path_template=route_path,
                framework="nuxt",
                handler_name="default",
                file_path=file.relative_path,
                line_start=1,
                api_version=_extract_api_version(route_path),
            )
        )

    imported_fws: dict[str, str] = {}
    matched_fws: set[str] = set()
    for m in _JS_IMPORT_RE.finditer(code):
        if m.group(1):
            continue
        clause, pkg = m.group(2), m.group(4)
        fw_id = _match_js_fw(pkg)
        if not fw_id:
            continue
        matched_fws.add(fw_id)
        obs = fw_obs[fw_id]
        obs.source_files.add(file.relative_path)
        obs.add_ev(
            obs.import_evidence,
            make_line_evidence(
                file,
                line_number=_line_of(code, m.start()),
                snippet=None,
                collector="api_framework_detector",
                status=EvidenceStatus.INFERRED,
                confidence=0.8,
                details={"framework": fw_id, "detection_method": "js_ts_import", "module": pkg},
            ),
            3,
            f"js_imp:{pkg}",
        )
        named = re.search(r"\{([^}]*)\}", clause)
        if named:
            before_brace = clause[: named.start()].strip().rstrip(",").strip()
            if re.fullmatch(r"[A-Za-z_$][A-Za-z0-9_$]*", before_brace):
                imported_fws[before_brace] = fw_id
            for raw_item in named.group(1).split(","):
                item = raw_item.strip()
                if not item or re.match(r"^type\s+", item):
                    continue
                parts = re.split(r"\s+as\s+", item, maxsplit=1)
                imported_fws[parts[-1].strip()] = fw_id
        else:
            default_id = re.sub(r"^\*\s+as\s+", "", clause).strip().split(",")[0].strip()
            if re.fullmatch(r"[A-Za-z_$][A-Za-z0-9_$]*", default_id):
                imported_fws[default_id] = fw_id

    for m in _JS_REQUIRE_RE.finditer(code):
        lhs, pkg = m.group(1).strip(), m.group(3)
        fw_id = _match_js_fw(pkg)
        if not fw_id:
            continue
        matched_fws.add(fw_id)
        obs = fw_obs[fw_id]
        obs.source_files.add(file.relative_path)
        obs.add_ev(
            obs.import_evidence,
            make_line_evidence(
                file,
                line_number=_line_of(code, m.start()),
                snippet=None,
                collector="api_framework_detector",
                status=EvidenceStatus.INFERRED,
                confidence=0.8,
                details={"framework": fw_id, "detection_method": "js_ts_require", "module": pkg},
            ),
            3,
            f"js_req:{pkg}",
        )
        if lhs.startswith("{") and lhs.endswith("}"):
            for raw_item in lhs[1:-1].split(","):
                parts = [p.strip() for p in raw_item.split(":", 1)]
                local = parts[-1]
                if re.fullmatch(r"[A-Za-z_$][A-Za-z0-9_$]*", local):
                    imported_fws[local] = fw_id
        else:
            imported_fws[lhs] = fw_id

    if not matched_fws:
        return

    # NestJS controllers & method decorators.
    if "nestjs" in matched_fws:
        ctrl_match = _NEST_CTRL_RE.search(code)
        if ctrl_match:
            ctrl_prefix = ctrl_match.group(2) or ""
            _record_js_active("nestjs", _line_of(code, ctrl_match.start()), "js_ts_decorator", "Controller")
            for rm in _NEST_ROUTE_RE.finditer(code):
                http_m = rm.group(1).upper()
                sub = rm.group(3) or ""
                handler = rm.group(4) or "handler"
                full_p = _join_route_path(ctrl_prefix, sub)
                _add_route(
                    RouteRecord(
                        http_method=http_m,
                        path_template=full_p,
                        framework="nestjs",
                        handler_name=handler,
                        file_path=file.relative_path,
                        line_start=_line_of(code, rm.start()),
                        router_or_controller="Controller",
                        api_version=_extract_api_version(full_p),
                    )
                )

    app_vars: dict[str, tuple[str, str]] = {}
    for m in _JS_INIT_RE.finditer(code):
        var_name, callee, args_text = m.group(1), m.group(2), m.group(3)
        head = callee.split(".", 1)[0]
        if head in imported_fws:
            fw_id = imported_fws[head]
            if fw_id in {"express", "fastify", "koa", "hono"}:
                prefix = ""
                if fw_id == "koa":
                    pm = re.search(r"""prefix\s*:\s*(['"])([^'"]+)\1""", args_text)
                    if pm:
                        prefix = pm.group(2)
                app_vars[var_name] = (fw_id, prefix)
                _record_js_active(fw_id, _line_of(code, m.start()), "js_ts_init", callee)

    for m in _JS_USE_PREFIX_RE.finditer(code):
        parent_var, prefix, child_var = m.group(1), m.group(3), m.group(4)
        if parent_var in app_vars and child_var in app_vars:
            cfw, cp = app_vars[child_var]
            app_vars[child_var] = (cfw, _join_route_path(prefix, cp))

    for m in _JS_ROUTE_CALL_RE.finditer(code):
        recv, method, quote, raw_path = m.group(1), m.group(2), m.group(3), m.group(4)
        if recv not in app_vars:
            continue
        fw_id, prefix = app_vars[recv]
        is_dyn = quote == "`" and "${" in raw_path
        clean_p = _clean_path_no_query(raw_path)
        full_p = clean_p if is_dyn else _join_route_path(prefix, clean_p)
        line_no = _line_of(code, m.start())
        _record_js_active(fw_id, line_no, "js_ts_route", method)
        _add_route(
            RouteRecord(
                http_method=method.upper(),
                path_template=full_p,
                framework=fw_id,
                handler_name="anonymous",
                file_path=file.relative_path,
                line_start=line_no,
                router_or_controller=recv,
                api_version=_extract_api_version(full_p),
                is_dynamic=is_dyn,
                prefix_resolved=not is_dyn,
            )
        )


def analyze_api_frameworks_and_routes(
    files: list[ScannedFile],
    deps: list[DeclaredDependency],
) -> tuple[list[TechnologyMatch], list[TechnologyMatch], list[RouteRecord], int, list[str], bool]:
    """Return ``(endpoint_matches, framework_matches, routes, py_parse_errors, err_files, routes_truncated)``."""
    all_specs = {**_PY_FRAMEWORK_SPECS, **_JS_FRAMEWORK_SPECS}
    fw_obs: dict[str, FrameworkObs] = {
        fw_id: FrameworkObs(
            display_name=name,
            ecosystem="python" if fw_id in _PY_FRAMEWORK_SPECS else "npm",
        )
        for fw_id, (name, _deps) in all_specs.items()
    }
    routes: list[RouteRecord] = []
    routes_truncated = [False]
    mounted_prefixes: dict[str, tuple[str | None, bool]] = {}
    py_parse_errors = 0
    err_files: list[str] = []

    for f in files:
        if not f.is_readable or f.scan_status != "scanned":
            continue
        ext = f.extension.lower()
        if ext == ".py":
            if not _analyze_python_api_file(f, fw_obs, routes, mounted_prefixes=mounted_prefixes, routes_truncated=routes_truncated):
                py_parse_errors += 1
                if len(err_files) < 20:
                    err_files.append(f.relative_path)
        elif ext in _JS_TS_EXTS:
            _analyze_jsts_api_file(f, fw_obs, routes, routes_truncated)

    # Index manifest dependencies for API frameworks.
    for dep in deps:
        norm = dep.normalized_name or normalize_package_name(dep.name, dep.ecosystem)
        for fw_id, (_disp, dep_names) in all_specs.items():
            target_eco = "python" if fw_id in _PY_FRAMEWORK_SPECS else "npm"
            if dep.ecosystem not in {target_eco, "unknown"}:
                continue
            if norm in dep_names or dep.name.strip().lower() in dep_names:
                obs = fw_obs[fw_id]
                ln = normalize_line_number(dep.line_number)
                obs.add_ev(
                    obs.config_evidence,
                    EvidenceItem(
                        source=format_evidence_source(dep.manifest_file, ln),
                        file_path=dep.manifest_file,
                        line_start=ln,
                        line_end=ln,
                        snippet=None,
                        status=EvidenceStatus.CONFIGURATION_CONFIRMED,
                        confidence=0.9,
                        collector="api_framework_detector",
                        details={
                            "framework": fw_id,
                            "detection_method": "manifest_dependency",
                            "ecosystem": dep.ecosystem,
                            "normalized_name": norm,
                        },
                    ),
                    3,
                    f"manifest:{dep.manifest_file}:{norm}:{ln}",
                )

    endpoint_matches: list[TechnologyMatch] = []
    for rec in routes:
        label = f"{rec.http_method} {rec.path_template}".upper()
        details: dict[str, Any] = {
            "http_method": rec.http_method,
            "path_template": rec.path_template,
            "framework": rec.framework,
            "handler_name": rec.handler_name,
            "router_or_controller": rec.router_or_controller,
            "api_version": rec.api_version,
            "request_schema_refs": list(rec.request_schema_refs),
            "response_schema_refs": list(rec.response_schema_refs),
            "auth_dependencies": list(rec.auth_dependencies),
            "is_dynamic": rec.is_dynamic,
            "prefix_resolved": rec.prefix_resolved,
            "detection_method": "static_route_analysis",
            "runtime_verified": False,
        }
        if rec.raw_prefix is not None:
            details["raw_prefix"] = rec.raw_prefix
        endpoint_matches.append(
            TechnologyMatch(
                name=label,
                category="api_endpoint",
                status=EvidenceStatus.SOURCE_CONFIRMED if not rec.is_dynamic else EvidenceStatus.INFERRED,
                evidence=[
                    EvidenceItem(
                        source=format_evidence_source(rec.file_path, rec.line_start),
                        file_path=rec.file_path,
                        line_start=rec.line_start,
                        line_end=rec.line_start,
                        snippet=None,
                        status=EvidenceStatus.SOURCE_CONFIRMED if not rec.is_dynamic else EvidenceStatus.INFERRED,
                        confidence=0.95 if not rec.is_dynamic else 0.7,
                        collector="api_detector",
                        details=details,
                    )
                ],
                notes=f"{all_specs[rec.framework][0]} Route" + (" (dynamic/partial path)." if rec.is_dynamic else ""),
            )
        )

    framework_matches: list[TechnologyMatch] = []
    for fw_id, obs in fw_obs.items():
        if not (obs.active_evidence or obs.import_evidence or obs.config_evidence):
            continue
        if obs.active_evidence:
            status = EvidenceStatus.SOURCE_CONFIRMED
            ev = obs.active_evidence[:6] + obs.import_evidence[:2] + obs.config_evidence[:2]
            note = f"Confirmed {obs.display_name} API framework usage ({obs.route_count} route(s) discovered)."
        elif obs.import_evidence:
            status = EvidenceStatus.INFERRED
            ev = obs.import_evidence[:3] + obs.config_evidence[:2]
            note = f"{obs.display_name} imported in source without confirmed app/router initialization or routes."
        else:
            status = EvidenceStatus.CONFIGURATION_CONFIRMED
            ev = obs.config_evidence[:3]
            note = f"{obs.display_name} declared in manifest; no active source usage confirmed."

        ev[0] = ev[0].model_copy(
            update={
                "details": {
                    **ev[0].details,
                    "framework": fw_id,
                    "route_count": obs.route_count,
                    "dynamic_route_count": obs.dynamic_route_count,
                    "source_files": sorted(obs.source_files)[:30],
                    "runtime_verified": False,
                }
            }
        )
        framework_matches.append(
            TechnologyMatch(
                name=obs.display_name,
                category="framework",
                status=status,
                evidence=ev,
                notes=note,
            )
        )

    return endpoint_matches, framework_matches, routes, py_parse_errors, err_files, routes_truncated[0]
