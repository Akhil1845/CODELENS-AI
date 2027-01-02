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
from typing import Any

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
    # --- Phase D Security Posture Technologies (inventory only; security_verified=False) ---
    _AuthSpec(
        auth_id="cors",
        name="CORS Middleware",
        category="security_posture",
        py_deps=("django-cors-headers", "flask-cors"),
        npm_deps=("cors",),
        py_modules=("fastapi.middleware.cors", "starlette.middleware.cors", "corsheaders", "flask_cors"),
        py_symbols=frozenset({"CORSMiddleware", "CORS"}),
        npm_packages=("cors",),
        js_symbols=frozenset({"cors", "enableCors"}),
    ),
    _AuthSpec(
        auth_id="csrf",
        name="CSRF Protection",
        category="security_posture",
        py_deps=("flask-wtf",),
        npm_deps=("csurf", "csrf-csrf", "lusca"),
        py_modules=("django.middleware.csrf", "flask_wtf.csrf", "flask_wtf"),
        py_symbols=frozenset({"CsrfViewMiddleware", "CSRFProtect", "csrf_protect"}),
        npm_packages=("csurf", "csrf-csrf", "lusca"),
        js_symbols=frozenset({"csurf", "csrf", "doubleCsrf"}),
    ),
    _AuthSpec(
        auth_id="rate_limiting",
        name="Rate Limiting",
        category="security_posture",
        py_deps=("slowapi", "flask-limiter", "django-ratelimit"),
        npm_deps=("express-rate-limit", "@nestjs/throttler"),
        py_modules=("slowapi", "flask_limiter", "django_ratelimit"),
        py_symbols=frozenset({"Limiter", "ratelimit"}),
        npm_packages=("express-rate-limit", "@nestjs/throttler"),
        js_symbols=frozenset({"rateLimit", "ThrottlerModule", "ThrottlerGuard"}),
    ),
    _AuthSpec(
        auth_id="password_hashing",
        name="Password Hashing & Cryptography",
        category="cryptography",
        py_deps=("passlib", "bcrypt", "argon2-cffi", "cryptography"),
        npm_deps=("bcrypt", "bcryptjs", "argon2"),
        py_modules=("passlib", "bcrypt", "argon2", "cryptography", "hashlib"),
        py_symbols=frozenset({"CryptContext", "PasswordHasher", "hashpw", "checkpw", "gensalt", "scrypt", "pbkdf2_hmac", "Fernet", "hash", "verify"}),
        npm_packages=("bcrypt", "bcryptjs", "argon2", "crypto", "node:crypto"),
        js_symbols=frozenset({"hash", "hashSync", "compare", "scrypt", "scryptSync", "pbkdf2", "pbkdf2Sync"}),
    ),
    _AuthSpec(
        auth_id="cookie_session_posture",
        name="Cookie & Session Security Posture",
        category="security_posture",
        py_symbols=frozenset({"set_cookie"}),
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
    extra_meta: dict[str, Any] = field(default_factory=dict)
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
                        if al.name in {"fastapi.security", "hashlib"}:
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
                        if mod == "hashlib" and al.name not in {"scrypt", "pbkdf2_hmac"}:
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
                        if tid == "password_hashing" and sym in {"scrypt", "pbkdf2_hmac", "hashpw", "PasswordHasher"}:
                            algos: set[str] = obs.extra_meta.setdefault("algorithms", set())
                            algos.add("bcrypt" if sym == "hashpw" else ("argon2" if sym == "PasswordHasher" else sym.replace("_hmac", "")))
                        obs.add(obs.active_evidence, make_line_evidence(file, line_number=ln, snippet=None, collector="auth_detector", status=EvidenceStatus.SOURCE_CONFIRMED, confidence=0.95, details={"mechanism": tid, "detection_method": "python_ast_call", "symbol": sym}), 6, f"call:{sym}")
            elif "." in callee:
                head, tail = callee.rsplit(".", 1)
                if tail == "set_cookie":
                    kw_names = {kw.arg: kw.value for kw in node.keywords if kw.arg}
                    flags: dict[str, bool] = {}
                    for k in ("secure", "httponly"):
                        val_node = kw_names.get(k)
                        if isinstance(val_node, ast.Constant) and isinstance(val_node.value, bool):
                            flags[k] = val_node.value
                    samesite_node = kw_names.get("samesite")
                    samesite_val = (
                        samesite_node.value.lower()
                        if isinstance(samesite_node, ast.Constant) and isinstance(samesite_node.value, str) and samesite_node.value.lower() in {"lax", "strict", "none"}
                        else None
                    )
                    if flags or samesite_val:
                        obs = obs_map["cookie_session_posture"]
                        obs.source_files.add(file.relative_path)
                        obs.extra_meta["cookie_flags_observed"] = sorted(set(obs.extra_meta.get("cookie_flags_observed", [])) | set(flags.keys()) | ({"samesite"} if samesite_val else set()))
                        if "secure" in flags:
                            obs.extra_meta["secure_configured"] = bool(flags["secure"])
                        if "httponly" in flags:
                            obs.extra_meta["httponly_configured"] = bool(flags["httponly"])
                        if samesite_val:
                            obs.extra_meta["samesite"] = samesite_val
                        obs.add(obs.active_evidence, make_line_evidence(file, line_number=ln, snippet=None, collector="auth_detector", status=EvidenceStatus.SOURCE_CONFIRMED, confidence=0.92, details={"mechanism": "cookie_session_posture", "detection_method": "python_ast_call", "symbol": "set_cookie"}), 6, "call:set_cookie")
                elif tail == "add_middleware" and node.args:
                    mw_name = dotted_name(node.args[0])
                    if mw_name and mw_name in sym_aliases:
                        for tid, sym in sym_aliases[mw_name]:
                            if tid == "cors" and sym == "CORSMiddleware":
                                obs = obs_map["cors"]
                                obs.source_files.add(file.relative_path)
                                for kw in node.keywords:
                                    if kw.arg == "allow_origins" and isinstance(kw.value, (ast.List, ast.Tuple)):
                                        obs.extra_meta["static_origin_count"] = len(kw.value.elts)
                                    elif kw.arg == "allow_credentials" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, bool):
                                        obs.extra_meta["allow_credentials"] = kw.value.value
                                obs.add(obs.active_evidence, make_line_evidence(file, line_number=ln, snippet=None, collector="auth_detector", status=EvidenceStatus.SOURCE_CONFIRMED, confidence=0.95, details={"mechanism": "cors", "detection_method": "python_ast_middleware", "symbol": "CORSMiddleware"}), 6, "mw:CORSMiddleware")
                for tid in mod_aliases.get(head, []):
                    if tail in obs_map[tid].spec.py_symbols:
                        obs = obs_map[tid]
                        obs.source_files.add(file.relative_path)
                        if tid == "password_hashing" and tail in {"scrypt", "pbkdf2_hmac", "hashpw"}:
                            algos2: set[str] = obs.extra_meta.setdefault("algorithms", set())
                            algos2.add("bcrypt" if tail == "hashpw" else tail.replace("_hmac", ""))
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
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                tn = dotted_name(t)
                if tn == "permission_classes":
                    has_rbac_import = any(
                        tid == "rbac" for entries in sym_aliases.values() for tid, _sym in entries
                    ) or any("rbac" in tids for tids in mod_aliases.values())
                    if has_rbac_import:
                        obs = obs_map["rbac"]
                        obs.source_files.add(file.relative_path)
                        obs.add(obs.active_evidence, make_line_evidence(file, line_number=ln, snippet=None, collector="auth_detector", status=EvidenceStatus.SOURCE_CONFIRMED, confidence=0.92, details={"mechanism": "rbac", "detection_method": "python_ast_attr", "symbol": "permission_classes"}), 6, "attr:permission_classes")
                elif tn in {"SESSION_COOKIE_SECURE", "SESSION_COOKIE_HTTPONLY", "SESSION_COOKIE_SAMESITE", "CSRF_COOKIE_SECURE", "CSRF_COOKIE_HTTPONLY"}:
                    obs = obs_map["cookie_session_posture"]
                    obs.source_files.add(file.relative_path)
                    flags_set: set[str] = obs.extra_meta.setdefault("settings_keys", set())
                    flags_set.add(tn)
                    obs.add(obs.active_evidence, make_line_evidence(file, line_number=ln, snippet=None, collector="auth_detector", status=EvidenceStatus.CONFIGURATION_CONFIRMED, confidence=0.9, details={"mechanism": "cookie_session_posture", "detection_method": "python_ast_setting", "setting": tn}), 6, f"setting:{tn}")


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
            has_nestjs_import and s.auth_id in {"rbac", "auth_middleware", "cors", "rate_limiting"}
        ):
            continue
        for sym in s.js_symbols:
            pat = re.compile(rf"(?:@|\b){re.escape(sym)}\s*\(")
            hit = pat.search(code)
            if hit and (
                s.auth_id in imported_tids
                or (
                    has_nestjs_import
                    and sym in {"UseGuards", "AuthGuard", "Roles", "RolesGuard", "PermissionsGuard", "enableCors", "ThrottlerModule", "ThrottlerGuard"}
                )
            ):
                obs = obs_map[s.auth_id]
                obs.source_files.add(file.relative_path)
                obs.add(obs.active_evidence, make_line_evidence(file, line_number=code.count("\n", 0, hit.start()) + 1, snippet=None, collector="auth_detector", status=EvidenceStatus.SOURCE_CONFIRMED, confidence=0.9, details={"mechanism": s.auth_id, "detection_method": "js_ts_call", "symbol": sym}), 6, f"js_call:{sym}")

    # JS/TS cookie security flags (boolean/enum only, never secret values).
    if "cookie" in code.lower() and re.search(r"\b(?:httpOnly|sameSite|secure)\s*:", code):
        obs = obs_map["cookie_session_posture"]
        obs.source_files.add(file.relative_path)
        obs.add(obs.active_evidence, make_line_evidence(file, line_number=1, snippet=None, collector="auth_detector", status=EvidenceStatus.INFERRED, confidence=0.78, details={"mechanism": "cookie_session_posture", "detection_method": "js_ts_cookie_config"}), 3, "js_cookie_flags")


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
        has_source_confirmed = any(
            e.status == EvidenceStatus.SOURCE_CONFIRMED for e in obs.active_evidence
        )
        has_inferred_active = any(
            e.status == EvidenceStatus.INFERRED for e in obs.active_evidence
        )
        if has_source_confirmed:
            status = EvidenceStatus.SOURCE_CONFIRMED
            ev = obs.active_evidence[:6] + obs.import_evidence[:2] + obs.config_evidence[:2]
            note = (
                f"Observed {obs.spec.name} ({obs.spec.category}) in source architecture. "
                "Architectural discovery only; does not verify security posture."
            )
        elif obs.import_evidence or has_inferred_active:
            status = EvidenceStatus.INFERRED
            ev = (obs.active_evidence[:3] + obs.import_evidence[:3] + obs.config_evidence[:2])[:6]
            note = f"{obs.spec.name} observed via import or inferred configuration without confirmed enforcement call site."
        else:
            status = EvidenceStatus.CONFIGURATION_CONFIRMED
            ev = (obs.active_evidence[:3] + obs.config_evidence[:3])[:6]
            note = f"{obs.spec.name} declared in configuration or manifest without confirmed source enforcement."

        serial_extra = {
            k: sorted(v) if isinstance(v, set) else v
            for k, v in obs.extra_meta.items()
        }
        ev[0] = ev[0].model_copy(
            update={
                "details": {
                    **ev[0].details,
                    **serial_extra,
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
