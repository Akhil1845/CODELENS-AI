"""Regression checks for fail-closed DevOps boundaries."""

import pytest

from devops.browser_testing.playwright_runner import run_browser_checks
from devops.rollback.manager import build_rollback_preview


@pytest.mark.asyncio
async def test_browser_does_not_launch_without_egress_isolation() -> None:
    result = await run_browser_checks(
        "https://example.com", url_validator=lambda _: (True, None, ["8.8.8.8"])
    )
    assert result["executed"] is False
    assert result["status"] == "blocked"
    assert "network isolation" in result["error"]


def test_rollback_preview_requires_history_in_requested_environment() -> None:
    result = build_rollback_preview(
        "project", target_revision="rev1", environment="production", history=[]
    )
    assert result["eligible"] is False
