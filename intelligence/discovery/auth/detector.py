"""Authentication and authorization architecture discovery (Phase C).

Identifies architectural mechanisms only — NOT a security vulnerability scanner:
    - Authentication: JWT, OAuth 2.0, OpenID Connect, Session, Cookie,
      API-Key, Basic, Bearer-Token, Auth Middleware.
    - Authorization: RBAC, Permission/Role Checks, Route Guards, Policy Refs.

Never captures tokens, secrets, passwords, or signing keys, and never claims a
mechanism is secure merely because it is present.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field

from intelligence.detectors.pattern_matcher import _filter_non_python_lines
from intelligence.discovery.agents.scope import dotted_name
from intelligence.discovery.apis.routes import RouteRecord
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


@dataclass(frozen=True)
class _AuthSpec:
    auth_id: str
    name: str
    category: str  # "authentication" | "authorization"
    py_deps: tuple[str, ...] = ()
    npm_deps: tuple[str, ...] = ()
    py_modules: tuple[str, ...] = ()
    py_symbols: frozenset[str] = frozenset()
    npm_packages: tuple[str, ...] = ()
    js_symbols: frozenset[str] = frozenset()
    route_hint_re: re.Pattern[str] | None = None


_AUTH_SPECS: tuple[_AuthSpec, ...] = (
    _AuthSpec(
        auth_id="jwt",
        name="JWT Authentication",
        category="authentication",
        py_deps=("pyjwt", "python-jose", "flask-jwt-extended"),
        npm_deps=("jsonwebtoken", "jose", "@nestjs/jwt"),
        py_modules=("jwt", "jose", "flask_jwt_extended"),
        py_symbols=frozenset({"encode", "decode", "jwt_required", "create_access_token", "JWTManager"}),
        npm_packages=("jsonwebtoken", "jose", "@nestjs/jwt"),
        js_symbols=frozenset({"sign", "verify", "jwtVerify", "SignJWT", "JwtModule"}),
        route_hint_re=re.compile(r"jwt", re.IGNORECASE),
    ),
    _AuthSpec(
        auth_id="oauth2",
        name="OAuth 2.0",
        category="authentication",
        py_deps=("authlib", "oauthlib"),
        npm_deps=("passport", "passport-oauth2", "next-auth"),
        py_modules=("authlib", "oauthlib", "fastapi.security"),
        py_symbols=frozenset({"OAuth2PasswordBearer", "OAuth2AuthorizationCodeBearer", "OAuth", "OAuth2Session"}),
        npm_packages=("passport", "passport-oauth2", "next-auth"),
        js_symbols=frozenset({"OAuth2Strategy", "NextAuth"}),
        route_hint_re=re.compile(r"oauth", re.IGNORECASE),
    ),
    _AuthSpec(
        auth_id="oidc",
        name="OpenID Connect (OIDC)",
        category="authentication",
        py_deps=("python-keycloak",),
        npm_deps=("openid-client",),
        py_modules=("keycloak", "fastapi.security"),
        py_symbols=frozenset({"OpenIdConnect", "KeycloakOpenID"}),
        npm_packages=("openid-client",),
        js_symbols=frozenset({"Issuer"}),
        route_hint_re=re.compile(r"oidc|openid", re.IGNORECASE),
    ),
    _AuthSpec(
        auth_id="session_auth",
        name="Session Authentication",
        category="authentication",
        py_deps=("flask-login",),
        npm_deps=("express-session",),
        py_modules=("flask_login", "starlette.middleware.sessions", "django.contrib.sessions"),
        py_symbols=frozenset({"SessionMiddleware", "LoginManager", "login_required", "login_user"}),
        npm_packages=("express-session",),
        js_symbols=frozenset({"session"}),
        route_hint_re=re.compile(r"login_required|session", re.IGNORECASE),
    ),
    _AuthSpec(
        auth_id="cookie_auth",
        name="Cookie-Based Authentication",
        category="authentication",
        npm_deps=("cookie-parser",),
        py_modules=("fastapi.security",),
        py_symbols=frozenset({"APIKeyCookie"}),
        npm_packages=("cookie-parser",),
        js_symbols=frozenset({"cookieParser"}),
    ),
    _AuthSpec(
        auth_id="api_key_auth",
        name="API Key Authentication",
        category="authentication",
        py_modules=("fastapi.security",),
        py_symbols=frozenset({"APIKeyHeader", "APIKeyQuery"}),
        route_hint_re=re.compile(r"api_?key", re.IGNORECASE),
    ),
    _AuthSpec(
        auth_id="basic_auth",
        name="HTTP Basic Authentication",
        category="authentication",
        py_modules=("fastapi.security",),
        py_symbols=frozenset({"HTTPBasic", "HTTPBasicCredentials"}),
    ),
    _AuthSpec(
        auth_id="bearer_auth",
        name="Bearer Token Authentication",
        category="authentication",
        py_modules=("fastapi.security",),
        py_symbols=frozenset({"HTTPBearer", "HTTPAuthorizationCredentials"}),
        route_hint_re=re.compile(r"bearer|current_user", re.IGNORECASE),
    ),
    _AuthSpec(
        auth_id="auth_middleware",
        name="Authentication Middleware & Guards",
        category="authentication",
        npm_deps=("@nestjs/passport",),
        py_modules=("django.contrib.auth", "starlette.middleware.authentication"),
        py_symbols=frozenset({"AuthenticationMiddleware", "BaseAuthentication", "TokenAuthentication", "SessionAuthentication"}),
        npm_packages=("@nestjs/passport",),
        js_symbols=frozenset({"UseGuards", "AuthGuard", "PassportStrategy"}),
        route_hint_re=re.compile(r"auth|guard", re.IGNORECASE),
    ),
    _AuthSpec(
        auth_id="rbac",
        name="RBAC & Permission Authorization",
        category="authorization",
        py_modules=("rest_framework.permissions", "django.contrib.auth.decorators"),
        py_symbols=frozenset({"permission_required", "user_passes_test", "permission_classes", "IsAuthenticated", "IsAdminUser", "BasePermission", "roles_required", "require_role"}),
        js_symbols=frozenset({"Roles", "SetMetadata", "PermissionsGuard", "RolesGuard"}),
        route_hint_re=re.compile(r"role|permission|rbac|authorize|scope", re.IGNORECASE),
    ),
)


@dataclass
class _AuthObs:
    spec: _AuthSpec
    active_evidence: list[EvidenceItem] = field(default_factory=list)
    import_evidence: list[EvidenceItem] = field(default_factory=list)
    config_evidence: list[EvidenceItem] = field(default_factory=list)
    protected_routes: set[str] = field(default_factory=set)
    source_files: set[str] = field(default_factory=set)
    seen_keys: set[tuple[str | None, int | None, str]] = field(default_factory=set)

    def add(self, bucket: list[EvidenceItem], ev: EvidenceItem, limit: int, kind: str) -> None:
        key = (ev.file_path, ev.line_start, kind)
        if key in self.seen_keys or len(bucket) >= limit:
            return
        self.seen_keys.add(key)
        bucket.append(ev)


def _mod_matches(mod: str, candidate: str) -> bool:
    return mod == candidate or mod.startswith(f"{candidate}.")


def _analyze_python_auth(file: ScannedFile, obs_map: dict[str, _AuthObs]) -> None:
    if not isinstance(file.content, str):
        return
    try:
        tree = ast.parse(file.content, filename=file.relative_path)
    except (SyntaxError, ValueError, TypeError):
        return

    mod_aliases: dict[str, list[str]] = {}
    sym_aliases: dict[str, list[tuple[str, str]]] = {}

    for node in ast.walk(tree):
        ln = normalize_line_number(getattr(node, "lineno", None))
        if isinstance(node, ast.Import):
            for al in node.names:
                tids = [s.auth_id for s in _AUTH_SPECS if any(_mod_matches(al.name, pm) for pm in s.py_modules)]
                if tids:
                    mod_aliases.setdefault(al.asname or al.name, []).extend(tids)
                    for tid in tids:
                        if al.name == "fastapi.security":
                            continue
                        obs = obs_map[tid]
                        obs.source_files.add(file.relative_path)
                        obs.add(obs.import_evidence, make_line_evidence(file, line_number=ln, snippet=None, collector="auth_detector", status=EvidenceStatus.INFERRED, confidence=0.8, details={"mechanism": tid, "detection_method": "python_ast_import", "module": al.name}), 3, f"imp:{al.name}")
        elif isinstance(node, ast.ImportFrom) and (node.level or 0) == 0 and node.module:
            mod = node.module
            for al in node.names:
                if al.name == "*":
                    continue
                matched_tids: list[str] = []
                for s in _AUTH_SPECS:
                    if any(_mod_matches(mod, pm) for pm in s.py_modules):
                        # For shared fastapi.security, require exact symbol match to avoid misattribution.
                        if mod.startswith("fastapi.security") and al.name not in s.py_symbols:
                            continue
                        matched_tids.append(s.auth_id)
                if matched_tids:
                    bound = al.asname or al.name
                    for tid in matched_tids:
                        sym_aliases.setdefault(bound, []).append((tid, al.name))
                        obs = obs_map[tid]
                        obs.source_files.add(file.relative_path)
                        obs.add(obs.import_evidence, make_line_evidence(file, line_number=ln, snippet=None, collector="auth_detector", status=EvidenceStatus.INFERRED, confidence=0.82, details={"mechanism": tid, "detection_method": "python_ast_import", "module": mod, "symbol": al.name}), 3, f"imp:{mod}:{al.name}")

    for node in ast.walk(tree):
        ln = normalize_line_number(getattr(node, "lineno", None))
        if isinstance(node, ast.Call):
            callee = dotted_name(node.func)
            if not callee:
                continue
            if callee in sym_aliases:
                for tid, sym in sym_aliases[callee]:
                    if sym in obs_map[tid].spec.py_symbols:
                        obs = obs_map[tid]
                        obs.source_files.add(file.relative_path)
                        obs.add(obs.active_evidence, make_line_evidence(file, line_number=ln, snippet=None, collector="auth_detector", status=EvidenceStatus.SOURCE_CONFIRMED, confidence=0.95, details={"mechanism": tid, "detection_method": "python_ast_call", "symbol": sym}), 6, f"call:{sym}")
            elif "." in callee:
                head, tail = callee.rsplit(".", 1)
                for tid in mod_aliases.get(head, []):
                    if tail in obs_map[tid].spec.py_symbols:
                        obs = obs_map[tid]
                        obs.source_files.add(file.relative_path)
                        obs.add(obs.active_evidence, make_line_evidence(file, line_number=ln, snippet=None, collector="auth_detector", status=EvidenceStatus.SOURCE_CONFIRMED, confidence=0.95, details={"mechanism": tid, "detection_method": "python_ast_call", "symbol": tail}), 6, f"call:{tail}")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for dec in node.decorator_list:
                target = dec.func if isinstance(dec, ast.Call) else dec
                dname = dotted_name(target)
                if dname and dname in sym_aliases:
                    for tid, sym in sym_aliases[dname]:
                        if sym in obs_map[tid].spec.py_symbols:
                            obs = obs_map[tid]
                            obs.source_files.add(file.relative_path)
                            obs.add(obs.active_evidence, make_line_evidence(file, line_number=normalize_line_number(dec.lineno), snippet=None, collector="auth_detector", status=EvidenceStatus.SOURCE_CONFIRMED, confidence=0.95, details={"mechanism": tid, "detection_method": "python_ast_decorator", "symbol": sym}), 6, f"dec:{sym}:{node.name}")
        elif isinstance(node, ast.Assign) and any(dotted_name(t) == "permission_classes" for t in node.targets):
            has_rbac_import = any(
                tid == "rbac" for entries in sym_aliases.values() for tid, _sym in entries
            ) or any("rbac" in tids for tids in mod_aliases.values())
            if has_rbac_import:
                obs = obs_map["rbac"]
                obs.source_files.add(file.relative_path)
                obs.add(obs.active_evidence, make_line_evidence(file, line_number=ln, snippet=None, collector="auth_detector", status=EvidenceStatus.SOURCE_CONFIRMED, confidence=0.92, details={"mechanism": "rbac", "detection_method": "python_ast_attr", "symbol": "permission_classes"}), 6, "attr:permission_classes")


_JS_IMP_RE = re.compile(
    r"""\bimport\s+(?:(type)\s+)?([A-Za-z0-9_${},\s*]+?)\s+from\s+(['"])([^'"\s]+)\3"""
)
_JS_REQ_RE = re.compile(
    r"""\b(?:const|let|var)\s+(\{[^};]+\}|[A-Za-z_$][A-Za-z0-9_$]*)\s*=\s*require\s*\(\s*(['"])([^'"\s]+)\2\s*\)"""
)


def _analyze_jsts_auth(file: ScannedFile, obs_map: dict[str, _AuthObs]) -> None:
    ext = file.extension.lower()
    if ext not in _JS_TS_EXTS or not isinstance(file.content, str):
        return
    norm_ext = ".js" if ext in {".mjs", ".cjs"} else (".ts" if ext in {".mts", ".cts"} else ext)
    code = "\n".join(_filter_non_python_lines(norm_ext, file.content.splitlines()))
    imported_tids: set[str] = set()
    has_nestjs_import = False

    for m in _JS_IMP_RE.finditer(code):
        if m.group(1):
            continue
        pkg = m.group(4)
        if pkg.startswith("@nestjs/"):
            has_nestjs_import = True
        for s in _AUTH_SPECS:
            if any(pkg == p or pkg.startswith(f"{p}/") for p in s.npm_packages):
                imported_tids.add(s.auth_id)
                obs = obs_map[s.auth_id]
                obs.source_files.add(file.relative_path)
                obs.add(obs.import_evidence, make_line_evidence(file, line_number=code.count("\n", 0, m.start()) + 1, snippet=None, collector="auth_detector", status=EvidenceStatus.INFERRED, confidence=0.8, details={"mechanism": s.auth_id, "detection_method": "js_ts_import", "module": pkg}), 3, f"js_imp:{pkg}")

    for m in _JS_REQ_RE.finditer(code):
        pkg = m.group(3)
        if pkg.startswith("@nestjs/"):
            has_nestjs_import = True
        for s in _AUTH_SPECS:
            if any(pkg == p or pkg.startswith(f"{p}/") for p in s.npm_packages):
                imported_tids.add(s.auth_id)
                obs = obs_map[s.auth_id]
                obs.source_files.add(file.relative_path)
                obs.add(obs.import_evidence, make_line_evidence(file, line_number=code.count("\n", 0, m.start()) + 1, snippet=None, collector="auth_detector", status=EvidenceStatus.INFERRED, confidence=0.8, details={"mechanism": s.auth_id, "detection_method": "js_ts_require", "module": pkg}), 3, f"js_req:{pkg}")

    for s in _AUTH_SPECS:
        if s.auth_id not in imported_tids and not (
            has_nestjs_import and s.auth_id in {"rbac", "auth_middleware"}
        ):
            continue
        for sym in s.js_symbols:
            pat = re.compile(rf"(?:@|\b){re.escape(sym)}\s*\(")
            hit = pat.search(code)
            if hit and (
                s.auth_id in imported_tids
                or (
                    has_nestjs_import
                    and sym in {"UseGuards", "AuthGuard", "Roles", "RolesGuard", "PermissionsGuard"}
                )
            ):
                obs = obs_map[s.auth_id]
                obs.source_files.add(file.relative_path)
                obs.add(obs.active_evidence, make_line_evidence(file, line_number=code.count("\n", 0, hit.start()) + 1, snippet=None, collector="auth_detector", status=EvidenceStatus.SOURCE_CONFIRMED, confidence=0.9, details={"mechanism": s.auth_id, "detection_method": "js_ts_call", "symbol": sym}), 6, f"js_call:{sym}")


def discover_auth_architecture(
    files: list[ScannedFile],
    deps: list[DeclaredDependency],
    routes: list[RouteRecord] | None = None,
) -> list[TechnologyMatch]:
    """Identify authentication & authorization architecture mechanisms cleanly."""
    obs_map: dict[str, _AuthObs] = {s.auth_id: _AuthObs(spec=s) for s in _AUTH_SPECS}

    for f in files:
        if not f.is_readable or f.scan_status != "scanned":
            continue
        if f.extension.lower() == ".py":
            _analyze_python_auth(f, obs_map)
        elif f.extension.lower() in _JS_TS_EXTS:
            _analyze_jsts_auth(f, obs_map)

    for dep in deps:
        norm = dep.normalized_name or normalize_package_name(dep.name, dep.ecosystem)
        raw_l = dep.name.strip().lower()
        for s in _AUTH_SPECS:
            matched = (
                (dep.ecosystem in {"python", "unknown"} and (norm in s.py_deps or raw_l in s.py_deps))
                or (dep.ecosystem in {"npm", "unknown"} and (norm in s.npm_deps or raw_l in s.npm_deps))
            )
            if not matched:
                continue
            obs = obs_map[s.auth_id]
            ln = normalize_line_number(dep.line_number)
            obs.add(obs.config_evidence, EvidenceItem(source=format_evidence_source(dep.manifest_file, ln), file_path=dep.manifest_file, line_start=ln, line_end=ln, snippet=None, status=EvidenceStatus.CONFIGURATION_CONFIRMED, confidence=0.9, collector="auth_detector", details={"mechanism": s.auth_id, "detection_method": "manifest_dependency", "ecosystem": dep.ecosystem, "normalized_name": norm}), 3, f"manifest:{dep.manifest_file}:{norm}:{ln}")

    # Link route auth dependencies to matching mechanisms where evidence-backed.
    for route in routes or []:
        route_label = f"{route.http_method} {route.path_template}"
        for dep_ref in route.auth_dependencies:
            for s in _AUTH_SPECS:
                if s.route_hint_re and s.route_hint_re.search(dep_ref):
                    obs = obs_map[s.auth_id]
                    if obs.active_evidence or obs.import_evidence or obs.config_evidence:
                        if len(obs.protected_routes) < 30:
                            obs.protected_routes.add(route_label)

    matches: list[TechnologyMatch] = []
    for obs in obs_map.values():
        if not (obs.active_evidence or obs.import_evidence or obs.config_evidence):
            continue
        if obs.active_evidence:
            status = EvidenceStatus.SOURCE_CONFIRMED
            ev = obs.active_evidence[:6] + obs.import_evidence[:2] + obs.config_evidence[:2]
            note = (
                f"Observed {obs.spec.name} ({obs.spec.category}) in source architecture. "
                "Architectural discovery only; does not verify security posture."
            )
        elif obs.import_evidence:
            status = EvidenceStatus.INFERRED
            ev = obs.import_evidence[:3] + obs.config_evidence[:2]
            note = f"{obs.spec.name} imported without confirmed enforcement call site."
        else:
            status = EvidenceStatus.CONFIGURATION_CONFIRMED
            ev = obs.config_evidence[:3]
            note = f"{obs.spec.name} dependency declared without confirmed source usage."

        ev[0] = ev[0].model_copy(
            update={
                "details": {
                    **ev[0].details,
                    "mechanism": obs.spec.auth_id,
                    "architecture_role": obs.spec.category,
                    "protected_routes": sorted(obs.protected_routes),
                    "source_files": sorted(obs.source_files)[:30],
                    "security_verified": False,
                    "runtime_verified": False,
                }
            }
        )
        matches.append(
            TechnologyMatch(
                name=obs.spec.name,
                category=obs.spec.category,
                status=status,
                evidence=ev,
                notes=note,
            )
        )
    return matches
