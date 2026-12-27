"""Validation helpers for build commands, CORS, API URLs, and OAuth redirect URLs."""

from __future__ import annotations

import ipaddress
import re
from typing import Any
from urllib.parse import urlparse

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


def validate_build_command(command: str) -> dict[str, Any]:
    """Validate a deployment build command for syntax safety and secret hygiene."""
    errors: list[str] = []
    warnings: list[str] = []
    security_findings: list[str] = []

    stripped = (command or "").strip()
    if not stripped:
        errors.append("Build command must not be empty.")
        return {
            "valid": False,
            "errors": errors,
            "warnings": warnings,
            "security_findings": security_findings,
        }

    if len(stripped) > 512:
        errors.append("Build command exceeds maximum length of 512 characters.")
    if "\n" in stripped or "\r" in stripped:
        warnings.append("Multi-line build command detected; prefer a single script invocation.")

    for pattern, message in _DANGEROUS_BUILD_PATTERNS:
        if pattern.search(stripped):
            security_findings.append(message)

    return {
        "valid": not errors and not security_findings,
        "command": stripped,
        "errors": errors,
        "warnings": warnings,
        "security_findings": security_findings,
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
    seen: set[str] = set()
    prod = _is_prod(environment)

    if not origins:
        warnings.append("CORS origins list is empty; cross-origin browser requests will be blocked.")

    for raw in origins:
        origin = (raw or "").strip()
        if not origin:
            errors.append("CORS origin must not be empty.")
            continue
        if origin in seen:
            warnings.append(f"Duplicate CORS origin: {origin}")
        seen.add(origin)

        if origin == "*":
            if allow_credentials:
                errors.append(
                    "Wildcard CORS origin '*' cannot be combined with allow_credentials=True."
                )
                security_findings.append(
                    "Insecure CORS configuration: wildcard origin with credentials enabled."
                )
            elif prod:
                security_findings.append(
                    "Wildcard CORS origin '*' should not be used in production."
                )
            continue

        parsed = urlparse(origin)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            errors.append(f"Invalid CORS origin URL: '{origin}'.")
            continue
        if parsed.username is not None or parsed.password is not None:
            security_findings.append(f"CORS origin must not include credentials: '{origin}'.")
        if parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
            errors.append(f"CORS origin must not include path, query, or fragment: '{origin}'.")
        if origin.endswith("/"):
            warnings.append(f"CORS origin should not have a trailing slash: '{origin}'.")
        if prod and parsed.scheme != "https":
            security_findings.append(f"Production CORS origin should use HTTPS: '{origin}'.")
        if prod and _is_local_or_private_host(parsed.hostname):
            warnings.append(f"Production CORS origin points to local/private host: '{origin}'.")

    return {
        "valid": not errors and not security_findings,
        "errors": errors,
        "warnings": warnings,
        "security_findings": security_findings,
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
    prod = _is_prod(environment)

    items = list(urls.items()) if isinstance(urls, dict) else [(f"url[{i}]", u) for i, u in enumerate(urls)]
    if not items:
        warnings.append("No API URLs provided for validation.")

    for label, raw in items:
        value = (raw or "").strip()
        if not value:
            errors.append(f"{label}: API URL must not be empty.")
            continue
        parsed = urlparse(value)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            errors.append(f"{label}: Invalid API URL '{value}'.")
            continue
        if parsed.username is not None or parsed.password is not None:
            security_findings.append(f"{label}: API URL must not embed credentials.")
        if prod and parsed.scheme != "https":
            security_findings.append(f"{label}: Production API URL must use HTTPS ('{value}').")
        if prod and _is_local_or_private_host(parsed.hostname):
            security_findings.append(
                f"{label}: Production API URL must not point to local/private host ('{value}')."
            )
        if value.endswith("/") and parsed.path not in {"", "/"}:
            warnings.append(f"{label}: Trailing slash in API URL '{value}' may cause double slashes.")

    return {
        "valid": not errors and not security_findings,
        "errors": errors,
        "warnings": warnings,
        "security_findings": security_findings,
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
    prod = _is_prod(environment)

    if not urls:
        warnings.append("No OAuth redirect URLs provided.")

    for raw in urls:
        value = (raw or "").strip()
        if not value:
            errors.append("OAuth redirect URL must not be empty.")
            continue
        if "*" in value:
            security_findings.append(f"Wildcard OAuth redirect URL is forbidden: '{value}'.")
            continue
        parsed = urlparse(value)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            errors.append(f"Invalid OAuth redirect URL: '{value}'.")
            continue
        if parsed.username is not None or parsed.password is not None:
            security_findings.append(f"OAuth redirect URL must not embed credentials: '{value}'.")
        if parsed.fragment:
            errors.append(f"OAuth redirect URL must not include a fragment (#): '{value}'.")
        if prod and parsed.scheme != "https":
            security_findings.append(f"Production OAuth redirect URL must use HTTPS: '{value}'.")
        if prod and _is_local_or_private_host(parsed.hostname):
            security_findings.append(
                f"Production OAuth redirect URL must not point to local/private host: '{value}'."
            )
        if not parsed.path or parsed.path == "/":
            warnings.append(
                f"OAuth redirect URL '{value}' targets root '/'; prefer an explicit callback path."
            )
        if "redirect=" in parsed.query.lower() or "next=" in parsed.query.lower():
            warnings.append(
                f"OAuth redirect URL '{value}' contains nested redirect query parameters."
            )

    return {
        "valid": not errors and not security_findings,
        "errors": errors,
        "warnings": warnings,
        "security_findings": security_findings,
    }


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
) -> dict[str, Any]:
    """Run all requested deployment preflight validations and aggregate results."""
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

    all_valid = all(item.get("valid", False) for item in checks.values()) if checks else True
    return {
        "valid": all_valid,
        "environment": environment,
        "checks": checks,
        "total_errors": sum(len(item.get("errors", [])) for item in checks.values()),
        "total_warnings": sum(len(item.get("warnings", [])) for item in checks.values()),
        "total_security_findings": sum(
            len(item.get("security_findings", [])) for item in checks.values()
        ),
    }
