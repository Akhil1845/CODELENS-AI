"""Target URL health probe using httpx."""

from __future__ import annotations

from typing import Any

import httpx

from shared.enums import EvidenceStatus


async def probe_http_health(url: str) -> dict[str, Any]:
    """Perform a real HTTP GET probe against a deployment URL."""
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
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
