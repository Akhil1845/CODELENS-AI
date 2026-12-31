"""Validation helpers for build commands, CORS, API URLs, OAuth, runtimes, ports, and DB URLs."""

from __future__ import annotations

import ipaddress
import re
from typing import Any
from urllib.parse import parse_qs, urlparse

from devops.deployment.iac_configs import validate_provider_config
from devops.health.checker import is_disallowed_ip

_DANGEROUS_BUILD_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)\brm\s+-rf\s+/(\s|$|\*)"), "Destructive root filesystem deletion command."),
    (re.compile(r"(?i)(curl|wget)\s+.*\|\s*(sh|bash|zsh)"), "Piping remote script directly into a shell."),
    (re.compile(r"(?i)\bsudo\s+"), "Privilege escalation (sudo) in build command."),
    (re.compile(r"(?i)\bchmod\s+777\b"), "Overly permissive chmod 777 in build command."),
    (re.compile(r"(?i)\beval\s+"), "Use of eval in build command."),
    (
        re.compile(r"(?i)(sk-[A-Za-z0-9]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})"),
        "Possible hardcoded credential in build command.",
    ),
)

_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "0.0.0.0", "::1"})  # noqa: S104
_EOL_MIN_VERSIONS = {"python": (3, 10), "node": (18,), "java": (17,)}


def _is_prod(environment: str) -> bool:
    return environment.strip().lower() in {"prod", "production"}


def _is_local_or_private_host(hostname: str) -> bool:
    host = hostname.lower().rstrip(".")
    if host in _LOCAL_HOSTS or host.endswith(".localhost") or host.endswith(".local"):
        return True
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return is_disallowed_ip(host)


def _issue(
    severity: str,
    category: str,
    message: str,
    *,
    suggested_fix: str,
    file_path: str | None = None,
    line: int | None = None,
    remediation: str | None = None,
) -> dict[str, Any]:
    return {
        "severity": severity,
        "category": category,
        "file_path": file_path,
        "line": line,
        "message": message,
        "suggested_fix": suggested_fix,
        "remediation": remediation or suggested_fix,
    }


def validate_build_command(command: str) -> dict[str, Any]:
    """Statically validate a deployment build command without executing it on the host."""
    errors: list[str] = []
    warnings: list[str] = []
    security_findings: list[str] = []
    issues: list[dict[str, Any]] = []

    stripped = (command or "").strip()
    if not stripped:
        msg = "Build command must not be empty."
        errors.append(msg)
        issues.append(_issue("high", "build_command", msg, suggested_fix="Specify a deterministic build command (e.g., 'npm ci && npm run build')."))
        return {
            "valid": False,
            "errors": errors,
            "warnings": warnings,
            "security_findings": security_findings,
            "issues": issues,
        }

    if len(stripped) > 512:
        msg = "Build command exceeds maximum length of 512 characters."
        errors.append(msg)
        issues.append(_issue("medium", "build_command", msg, suggested_fix="Move complex logic into a versioned build script."))
    if "\n" in stripped or "\r" in stripped:
        msg = "Multi-line build command detected; prefer a single script invocation."
        warnings.append(msg)
        issues.append(_issue("low", "build_command", msg, suggested_fix="Consolidate into a single shell command or script."))

    for pattern, message in _DANGEROUS_BUILD_PATTERNS:
        if pattern.search(stripped):
            security_findings.append(message)
            issues.append(
                _issue(
                    "critical",
                    "security",
                    message,
                    suggested_fix="Remove unsafe shell constructs and hardcoded secrets; inject secrets via environment variables.",
                )
            )

    return {
        "valid": not errors and not security_findings,
        "command": stripped,
        "errors": errors,
        "warnings": warnings,
        "security_findings": security_findings,
        "issues": issues,
    }


def validate_cors_config(
    origins: list[str],
    *,
    allow_credentials: bool = False,
    environment: str = "production",
) -> dict[str, Any]:
    """Validate CORS allowed origins against browser rules and production security."""
    errors: list[str] = []
    warnings: list[str] = []
    security_findings: list[str] = []
    issues: list[dict[str, Any]] = []
    seen: set[str] = set()
    prod = _is_prod(environment)

    if not origins:
        msg = "CORS origins list is empty; cross-origin browser requests will be blocked."
        warnings.append(msg)
        issues.append(_issue("low", "cors", msg, suggested_fix="Add explicit allowed frontend origins."))

    for raw in origins:
        origin = (raw or "").strip()
        if not origin:
            msg = "CORS origin must not be empty."
            errors.append(msg)
            issues.append(_issue("medium", "cors", msg, suggested_fix="Remove blank entries from CORS origins."))
            continue
        if origin in seen:
            msg = f"Duplicate CORS origin: {origin}"
            warnings.append(msg)
            issues.append(_issue("info", "cors", msg, suggested_fix="Deduplicate CORS origin list."))
        seen.add(origin)

        if origin == "*":
            if allow_credentials:
                msg = "Wildcard CORS origin '*' cannot be combined with allow_credentials=True."
                errors.append(msg)
                security_findings.append("Insecure CORS configuration: wildcard origin with credentials enabled.")
                issues.append(
                    _issue(
                        "critical",
                        "cors_security",
                        msg,
                        suggested_fix="Replace '*' with explicit HTTPS frontend origins when credentials are enabled.",
                    )
                )
            elif prod:
                msg = "Wildcard CORS origin '*' should not be used in production."
                security_findings.append(msg)
                issues.append(_issue("high", "cors_security", msg, suggested_fix="Restrict CORS origins to exact production domains."))
            continue

        parsed = urlparse(origin)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            msg = f"Invalid CORS origin URL: '{origin}'."
            errors.append(msg)
            issues.append(_issue("medium", "cors", msg, suggested_fix="Use a full scheme + host origin such as 'https://app.example.com'."))
            continue
        if parsed.username is not None or parsed.password is not None:
            msg = f"CORS origin must not include credentials: '{origin}'."
            security_findings.append(msg)
            issues.append(_issue("high", "cors_security", msg, suggested_fix="Remove embedded credentials from origin."))
        if parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
            msg = f"CORS origin must not include path, query, or fragment: '{origin}'."
            errors.append(msg)
            issues.append(_issue("medium", "cors", msg, suggested_fix="Strip path/query/fragment from CORS origin."))
        if origin.endswith("/"):
            msg = f"CORS origin should not have a trailing slash: '{origin}'."
            warnings.append(msg)
            issues.append(_issue("low", "cors", msg, suggested_fix=f"Use '{origin.rstrip('/')}'."))
        if prod and parsed.scheme != "https":
            msg = f"Production CORS origin should use HTTPS: '{origin}'."
            security_findings.append(msg)
            issues.append(_issue("high", "cors_security", msg, suggested_fix="Upgrade origin scheme to https://."))
        if prod and _is_local_or_private_host(parsed.hostname):
            msg = f"Production CORS origin points to local/private host: '{origin}'."
            warnings.append(msg)
            issues.append(_issue("medium", "cors", msg, suggested_fix="Remove localhost/private origins from production CORS."))

    return {
        "valid": not errors and not security_findings,
        "errors": errors,
        "warnings": warnings,
        "security_findings": security_findings,
        "issues": issues,
    }


def validate_api_urls(
    urls: list[str] | dict[str, str],
    *,
    environment: str = "production",
) -> dict[str, Any]:
    """Validate API base/endpoint URLs for format, TLS, and production readiness."""
    errors: list[str] = []
    warnings: list[str] = []
    security_findings: list[str] = []
    issues: list[dict[str, Any]] = []
    prod = _is_prod(environment)

    items = list(urls.items()) if isinstance(urls, dict) else [(f"url[{i}]", u) for i, u in enumerate(urls)]
    if not items:
        warnings.append("No API URLs provided for validation.")

    for label, raw in items:
        value = (raw or "").strip()
        if not value:
            msg = f"{label}: API URL must not be empty."
            errors.append(msg)
            issues.append(_issue("medium", "api_url", msg, suggested_fix="Provide a valid HTTPS API URL."))
            continue
        parsed = urlparse(value)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            msg = f"{label}: Invalid API URL '{value}'."
            errors.append(msg)
            issues.append(_issue("medium", "api_url", msg, suggested_fix="Use a valid http(s):// URL."))
            continue
        if parsed.username is not None or parsed.password is not None:
            msg = f"{label}: API URL must not embed credentials."
            security_findings.append(msg)
            issues.append(_issue("critical", "api_url_security", msg, suggested_fix="Pass credentials via headers/secret manager."))
        if prod and parsed.scheme != "https":
            msg = f"{label}: Production API URL must use HTTPS ('{value}')."
            security_findings.append(msg)
            issues.append(_issue("high", "api_url_security", msg, suggested_fix="Use an https:// URL in production."))
        if prod and _is_local_or_private_host(parsed.hostname):
            msg = f"{label}: Production API URL must not point to local/private host ('{value}')."
            security_findings.append(msg)
            issues.append(_issue("high", "api_url", msg, suggested_fix="Point to a publicly reachable production endpoint."))
        if value.endswith("/") and parsed.path not in {"", "/"}:
            msg = f"{label}: Trailing slash in API URL '{value}' may cause double slashes."
            warnings.append(msg)
            issues.append(_issue("info", "api_url", msg, suggested_fix="Remove trailing slash."))

    return {
        "valid": not errors and not security_findings,
        "errors": errors,
        "warnings": warnings,
        "security_findings": security_findings,
        "issues": issues,
    }


def validate_oauth_redirect_urls(
    urls: list[str],
    *,
    environment: str = "production",
) -> dict[str, Any]:
    """Validate OAuth redirect/callback URLs to prevent open redirects and insecure callbacks."""
    errors: list[str] = []
    warnings: list[str] = []
    security_findings: list[str] = []
    issues: list[dict[str, Any]] = []
    prod = _is_prod(environment)

    if not urls:
        warnings.append("No OAuth redirect URLs provided.")

    for raw in urls:
        value = (raw or "").strip()
        if not value:
            msg = "OAuth redirect URL must not be empty."
            errors.append(msg)
            issues.append(_issue("medium", "oauth", msg, suggested_fix="Remove blank redirect URL entries."))
            continue
        if "*" in value:
            msg = f"Wildcard OAuth redirect URL is forbidden: '{value}'."
            security_findings.append(msg)
            issues.append(_issue("critical", "oauth_security", msg, suggested_fix="Register exact callback URLs without wildcards."))
            continue
        parsed = urlparse(value)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            msg = f"Invalid OAuth redirect URL: '{value}'."
            errors.append(msg)
            issues.append(_issue("medium", "oauth", msg, suggested_fix="Use an absolute HTTPS callback URL."))
            continue
        if parsed.username is not None or parsed.password is not None:
            msg = f"OAuth redirect URL must not embed credentials: '{value}'."
            security_findings.append(msg)
            issues.append(_issue("critical", "oauth_security", msg, suggested_fix="Remove embedded credentials from URL."))
        if parsed.fragment:
            msg = f"OAuth redirect URL must not include a fragment (#): '{value}'."
            errors.append(msg)
            issues.append(_issue("medium", "oauth", msg, suggested_fix="Remove the '#...' fragment per OAuth 2.0 RFC 6749."))
        if prod and parsed.scheme != "https":
            msg = f"Production OAuth redirect URL must use HTTPS: '{value}'."
            security_findings.append(msg)
            issues.append(_issue("high", "oauth_security", msg, suggested_fix="Require HTTPS for production OAuth callbacks."))
        if prod and _is_local_or_private_host(parsed.hostname):
            msg = f"Production OAuth redirect URL must not point to local/private host: '{value}'."
            security_findings.append(msg)
            issues.append(_issue("high", "oauth_security", msg, suggested_fix="Use your public production callback domain."))
        if not parsed.path or parsed.path == "/":
            msg = f"OAuth redirect URL '{value}' targets root '/'; prefer an explicit callback path."
            warnings.append(msg)
            issues.append(_issue("low", "oauth", msg, suggested_fix="Use an explicit route such as '/auth/callback'."))
        if "redirect=" in parsed.query.lower() or "next=" in parsed.query.lower():
            msg = f"OAuth redirect URL '{value}' contains nested redirect query parameters."
            warnings.append(msg)
            issues.append(_issue("medium", "oauth_security", msg, suggested_fix="Store post-login return targets in server-side state."))

    return {
        "valid": not errors and not security_findings,
        "errors": errors,
        "warnings": warnings,
        "security_findings": security_findings,
        "issues": issues,
    }


def validate_runtime_version(runtime: str, version: str | None) -> dict[str, Any]:
    """Check whether a declared runtime version meets minimum supported production versions."""
    errors: list[str] = []
    warnings: list[str] = []
    issues: list[dict[str, Any]] = []
    rt = runtime.strip().lower()
    if not version:
        msg = f"Runtime version for '{rt}' is not declared."
        warnings.append(msg)
        issues.append(_issue("low", "runtime_version", msg, suggested_fix=f"Pin a supported {rt} version in your manifest or version file."))
        return {"valid": True, "errors": errors, "warnings": warnings, "security_findings": [], "issues": issues}

    nums = tuple(int(p) for p in re.findall(r"\d+", version)[:2])
    minimum = _EOL_MIN_VERSIONS.get(rt)
    if minimum and nums and nums[: len(minimum)] < minimum:
        min_label = ".".join(str(x) for x in minimum)
        msg = f"Runtime '{rt} {version}' is below recommended minimum '{min_label}'."
        warnings.append(msg)
        issues.append(_issue("high", "runtime_version", msg, suggested_fix=f"Upgrade {rt} to >= {min_label} for security patches."))
    return {"valid": not errors, "errors": errors, "warnings": warnings, "security_findings": [], "issues": issues}


def validate_database_url(database_url: str, *, environment: str = "production") -> dict[str, Any]:
    """Validate database connection URL structure and TLS settings without logging credentials."""
    errors: list[str] = []
    warnings: list[str] = []
    security_findings: list[str] = []
    issues: list[dict[str, Any]] = []
    prod = _is_prod(environment)
    raw = (database_url or "").strip()

    if not raw:
        msg = "DATABASE_URL is empty."
        errors.append(msg)
        issues.append(_issue("high", "database", msg, suggested_fix="Provide DATABASE_URL via environment variable / secret manager."))
        return {"valid": False, "errors": errors, "warnings": warnings, "security_findings": security_findings, "issues": issues}

    if "${" in raw or "<" in raw:
        warnings.append("DATABASE_URL contains placeholder values; substitute real credentials at runtime via secret manager.")
        return {"valid": True, "errors": errors, "warnings": warnings, "security_findings": security_findings, "issues": issues}

    parsed = urlparse(raw)
    if not parsed.scheme or not parsed.hostname:
        msg = "DATABASE_URL is malformed (missing scheme or hostname)."
        errors.append(msg)
        issues.append(_issue("high", "database", msg, suggested_fix="Use format 'postgresql+psycopg://user:pass@host:5432/db?sslmode=require'."))
        return {"valid": False, "errors": errors, "warnings": warnings, "security_findings": security_findings, "issues": issues}

    query = parse_qs(parsed.query)
    sslmode = (query.get("sslmode") or [""])[0].lower()
    if prod and parsed.scheme.startswith(("postgres", "postgresql")) and sslmode not in {"require", "verify-ca", "verify-full"}:
        msg = "Production PostgreSQL DATABASE_URL should enforce sslmode=require (or verify-full)."
        security_findings.append(msg)
        issues.append(_issue("high", "database_security", msg, suggested_fix="Append '?sslmode=require' to DATABASE_URL."))

    if prod and _is_local_or_private_host(parsed.hostname):
        msg = "Production DATABASE_URL targets localhost/private host; confirm network VPC peering or use managed TLS endpoint."
        warnings.append(msg)
        issues.append(_issue("medium", "database", msg, suggested_fix="Verify database reachability from the deployment network."))

    return {
        "valid": not errors and not security_findings,
        "errors": errors,
        "warnings": warnings,
        "security_findings": security_findings,
        "issues": issues,
    }


def validate_port_mappings(ports: list[int | str]) -> dict[str, Any]:
    """Validate exposed container/service ports."""
    errors: list[str] = []
    warnings: list[str] = []
    issues: list[dict[str, Any]] = []
    seen: set[int] = set()
    for raw in ports:
        text = str(raw).strip()
        part = text.split("/")[0].split(":")[-1]
        if not part.isdigit():
            msg = f"Invalid port specification: '{text}'."
            errors.append(msg)
            issues.append(_issue("medium", "ports", msg, suggested_fix="Use integer port numbers in range 1-65535."))
            continue
        port = int(part)
        if not (1 <= port <= 65535):
            msg = f"Port out of valid range (1-65535): {port}."
            errors.append(msg)
            issues.append(_issue("high", "ports", msg, suggested_fix="Choose a port between 1 and 65535."))
            continue
        if port in seen:
            msg = f"Duplicate port mapping detected: {port}."
            warnings.append(msg)
            issues.append(_issue("low", "ports", msg, suggested_fix="Avoid binding multiple services to the same host port."))
        seen.add(port)
    return {"valid": not errors, "errors": errors, "warnings": warnings, "security_findings": [], "issues": issues}


def validate_deployment_config(
    *,
    environment: str = "production",
    build_command: str | None = None,
    cors_origins: list[str] | None = None,
    cors_allow_credentials: bool = False,
    api_urls: list[str] | dict[str, str] | None = None,
    oauth_redirect_urls: list[str] | None = None,
    provider: str | None = None,
    provider_config_content: str | None = None,
    runtime: str | None = None,
    runtime_version: str | None = None,
    database_url: str | None = None,
    ports: list[int | str] | None = None,
) -> dict[str, Any]:
    """Run all requested deployment preflight validations and aggregate structured issues."""
    checks: dict[str, dict[str, Any]] = {}
    if build_command is not None:
        checks["build_command"] = validate_build_command(build_command)
    if cors_origins is not None:
        checks["cors"] = validate_cors_config(
            cors_origins,
            allow_credentials=cors_allow_credentials,
            environment=environment,
        )
    if api_urls is not None:
        checks["api_urls"] = validate_api_urls(api_urls, environment=environment)
    if oauth_redirect_urls is not None:
        checks["oauth_redirect_urls"] = validate_oauth_redirect_urls(
            oauth_redirect_urls, environment=environment
        )
    if provider and provider_config_content is not None:
        checks["provider_config"] = validate_provider_config(
            provider, provider_config_content, environment=environment
        )
    if runtime is not None:
        checks["runtime_version"] = validate_runtime_version(runtime, runtime_version)
    if database_url is not None:
        checks["database_url"] = validate_database_url(database_url, environment=environment)
    if ports is not None:
        checks["ports"] = validate_port_mappings(ports)

    all_issues = [item for chk in checks.values() for item in chk.get("issues", [])]
    all_valid = all(item.get("valid", False) for item in checks.values()) if checks else True
    return {
        "valid": all_valid,
        "environment": environment,
        "checks": checks,
        "issues": all_issues,
        "total_errors": sum(len(item.get("errors", [])) for item in checks.values()),
        "total_warnings": sum(len(item.get("warnings", [])) for item in checks.values()),
        "total_security_findings": sum(
            len(item.get("security_findings", [])) for item in checks.values()
        ),
    }
