"""Playwright browser smoke-testing hook."""

from __future__ import annotations

import importlib.util
from typing import Any

from shared.enums import EvidenceStatus


def check_playwright_capability(target_url: str | None = None) -> dict[str, Any]:
    """Report real Playwright runtime availability without fabricating browser checks."""
    has_playwright = importlib.util.find_spec("playwright") is not None
    if not has_playwright:
        return {
            "executed": False,
            "status": EvidenceStatus.NOT_IMPLEMENTED.value,
            "target_url": target_url,
            "reason": "Playwright Python package is not installed in this environment.",
        }
    return {
        "executed": False,
        "status": EvidenceStatus.CONFIGURATION_CONFIRMED.value,
        "target_url": target_url,
        "reason": "Playwright is installed; invoke explicitly against a running target URL.",
    }
