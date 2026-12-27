"""Target URL health probe using httpx with SSRF protections."""

from __future__ import annotations

import ipaddress
import socket
from typing import Any
from urllib.parse import urlparse

import httpx

from shared.enums import EvidenceStatus


def _is_disallowed_ip(ip_str: str) -> bool:
    addr = ipaddress.ip_address(ip_str)
    return (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
    )


def _validate_probe_target(url: str) -> str | None:
    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return "Only http and https URLs with a valid hostname are allowed."
    try:
        infos = socket.getaddrinfo(parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80))
    except socket.gaierror as exc:
        return f"Hostname resolution failed: {exc}"
    for info in infos:
        ip_str = info[4][0]
        if _is_disallowed_ip(ip_str):
            return f"Blocked probe to private or internal address ({ip_str})."
    return None


async def probe_http_health(url: str) -> dict[str, Any]:
    """Perform an SSRF-guarded HTTP GET probe against a public deployment URL."""
    validation_error = _validate_probe_target(url)
    if validation_error:
        return {
            "url": url,
            "reachable": False,
            "status_code": None,
            "status": EvidenceStatus.BLOCKED.value,
            "error": validation_error,
        }
    try:
        async with httpx.AsyncClient(timeout=5.0, follow_redirects=False) as client:
            resp = await client.get(url)
        return {
            "url": url,
            "reachable": True,
            "status_code": resp.status_code,
            "status": EvidenceStatus.RUNTIME_VERIFIED.value,
        }
    except Exception as exc:
        return {
            "url": url,
            "reachable": False,
            "status_code": None,
            "status": EvidenceStatus.BLOCKED.value,
            "error": f"{type(exc).__name__}: {exc}",
        }
