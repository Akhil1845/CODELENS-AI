"""Regression checks for fail-closed DevOps boundaries."""

from types import SimpleNamespace

import pytest

from devops.browser_testing.playwright_runner import run_browser_checks
from devops.rollback.manager import build_rollback_preview


def test_cloud_credential_selection_respects_id_provider_and_project() -> None:
    from backend.app.api.v1.endpoints.deployment import _select_cloud_credential

    credentials = [
        SimpleNamespace(id="a", provider="render", project_id="other"),
        SimpleNamespace(id="b", provider="vercel", project_id="project"),
        SimpleNamespace(id="c", provider="render", project_id="project"),
    ]
    assert _select_cloud_credential(credentials, "render", "project", None).id == "c"
    assert _select_cloud_credential(credentials, "render", "project", "a") is None
    assert _select_cloud_credential(credentials, "render", "project", "b") is None
    assert _select_cloud_credential(credentials, "render", "project", "missing") is None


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
