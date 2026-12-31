"""Target URL health probe and shared SSRF guards for DevOps checks."""

from __future__ import annotations

import ipaddress
import socket
from typing import Any
from urllib.parse import urlparse

import httpx

from shared.enums import EvidenceStatus

_BLOCKED_HOSTNAMES = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "ip6-localhost",
        "ip6-loopback",
        "metadata.google.internal",
        "metadata.goog",
        "instance-data",
    }
)
_BLOCKED_SUFFIXES = (".localhost", ".local", ".internal", ".home.arpa")
_CLOUD_METADATA_NETWORK = ipaddress.ip_network("169.254.169.254/32")
_MAX_PROBE_RESPONSE_BYTES = 250_000


def detect_dns_rebinding(initial_ips: list[str], latest_ips: list[str]) -> bool:
    """Return True if DNS resolution shifted to any disallowed or disjoint IP set."""
    if not initial_ips or not latest_ips:
        return True
    if any(_is_disallowed_ip(ip) for ip in latest_ips):
        return True
    return set(initial_ips).isdisjoint(set(latest_ips))


def _is_disallowed_ip(ip_str: str) -> bool:
    """Return True if an IP belongs to private, loopback, metadata, or non-global space."""
    # Strip IPv6 scope IDs (e.g., fe80::1%eth0) before parsing.
    cleaned = ip_str.split("%", 1)[0].strip()
    try:
        addr = ipaddress.ip_address(cleaned)
    except ValueError:
        return True
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    if addr in _CLOUD_METADATA_NETWORK:
        return True
    return (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
        or not addr.is_global
    )


def is_disallowed_ip(ip_str: str) -> bool:
    """Public alias for IP SSRF validation."""
    return _is_disallowed_ip(ip_str)


def validate_external_url(
    url: str,
    *,
    allow_http: bool = True,
    allowed_ports: set[int] | None = None,
    resolve_dns: bool = True,
) -> tuple[bool, str | None, list[str]]:
    """Validate an external URL against SSRF, credential smuggling, and internal hosts.

    Returns ``(is_valid, error_message, resolved_ips)``.
    """
    raw = (url or "").strip()
    if not raw:
        return False, "URL must not be empty.", []
    if any(ch.isspace() for ch in raw):
        return False, "URL must not contain whitespace.", []

    parsed = urlparse(raw)
    allowed_schemes = {"https", "http"} if allow_http else {"https"}
    if parsed.scheme.lower() not in allowed_schemes:
        schemes_label = "http and https" if allow_http else "https"
        return False, f"Only {schemes_label} URLs are allowed.", []
    if not parsed.hostname:
        return False, "URL must include a valid hostname.", []
    if parsed.username is not None or parsed.password is not None:
        return False, "URLs with embedded credentials are not allowed.", []

    hostname = parsed.hostname.lower().rstrip(".")
    if hostname in _BLOCKED_HOSTNAMES or hostname.endswith(_BLOCKED_SUFFIXES):
        return False, f"Blocked probe to internal hostname ({hostname}).", []

    try:
        port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
    except ValueError:
        return False, "URL contains an invalid port.", []

    if allowed_ports is not None and port not in allowed_ports:
        return False, f"Port {port} is not permitted for external requests.", []

    # Direct IP literal check before DNS lookup.
    try:
        literal_ip = ipaddress.ip_address(hostname.split("%", 1)[0])
    except ValueError:
        literal_ip = None

    if literal_ip is not None:
        if _is_disallowed_ip(str(literal_ip)):
            return False, f"Blocked probe to private or internal address ({literal_ip}).", []
        return True, None, [str(literal_ip)]

    if not resolve_dns:
        return True, None, []

    try:
        infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        return False, f"Hostname resolution failed: {exc}", []

    resolved_ips: list[str] = []
    for info in infos:
        ip_str = info[4][0]
        if _is_disallowed_ip(ip_str):
            return False, f"Blocked probe to private or internal address ({ip_str}).", []
        if ip_str not in resolved_ips:
            resolved_ips.append(ip_str)

    if not resolved_ips:
        return False, "Hostname resolved to no addresses.", []
    return True, None, resolved_ips


def _validate_probe_target(url: str) -> str | None:
    """Validate a probe URL and return an error message if blocked."""
    ok, error, _ = validate_external_url(url, allow_http=True, resolve_dns=True)
    return None if ok else error


def validate_redirect_chain_url(url: str, *, allow_http: bool = True) -> tuple[bool, str | None]:
    """Validate a redirect target URL with the same SSRF rules as the initial request."""
    ok, error, _ = validate_external_url(url, allow_http=allow_http, resolve_dns=True)
    return ok, error


async def probe_http_health(url: str, *, max_redirects: int = 0) -> dict[str, Any]:
    """Perform an SSRF-guarded HTTP GET probe against a public deployment URL.

    Redirects are disabled by default (``max_redirects=0``). When enabled, every hop
    is re-validated against SSRF rules before issuing the next request.
    """
    validation_error = _validate_probe_target(url)
    if validation_error:
        return {
            "url": url,
            "reachable": False,
            "status_code": None,
            "status": EvidenceStatus.BLOCKED.value,
            "error": validation_error,
        }

    current_url = url
    redirects_followed = 0
    try:
        async with httpx.AsyncClient(timeout=5.0, follow_redirects=False) as client:
            while True:
                async with client.stream("GET", current_url) as resp:
                    if resp.is_redirect and redirects_followed < max_redirects:
                        location = resp.headers.get("location")
                        if not location:
                            return {
                                "url": url,
                                "reachable": True,
                                "status_code": resp.status_code,
                                "status": EvidenceStatus.RUNTIME_VERIFIED.value,
                            }
                        next_url = str(resp.url.join(location))
                        ok, err = validate_redirect_chain_url(next_url)
                        if not ok:
                            return {
                                "url": url,
                                "final_url": next_url,
                                "reachable": False,
                                "status_code": resp.status_code,
                                "status": EvidenceStatus.BLOCKED.value,
                                "error": f"Redirect target blocked: {err}",
                            }
                        current_url = next_url
                        redirects_followed += 1
                        continue
                    bytes_read = 0
                    async for chunk in resp.aiter_bytes():
                        bytes_read += len(chunk)
                        if bytes_read >= _MAX_PROBE_RESPONSE_BYTES:
                            break
                    result: dict[str, Any] = {
                        "url": url,
                        "reachable": True,
                        "status_code": resp.status_code,
                        "status": EvidenceStatus.RUNTIME_VERIFIED.value,
                    }
                    if current_url != url:
                        result["final_url"] = current_url
                    return result
    except Exception as exc:
        return {
            "url": url,
            "reachable": False,
            "status_code": None,
            "status": EvidenceStatus.BLOCKED.value,
            "error": f"{type(exc).__name__}: {exc}",
        }
