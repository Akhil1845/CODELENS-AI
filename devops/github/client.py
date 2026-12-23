"""GitHub API integration client reading token strictly from environment settings."""

from __future__ import annotations

from typing import Any

import httpx

from backend.app.core.config import get_settings
from shared.enums import DeploymentStatus
from shared.schemas import DevOpsActionProposal


class GitHubClient:
    """Interfaces with GitHub REST API and prepares approval-gated PR proposals."""

    def is_configured(self) -> bool:
        return bool(get_settings().github_token.strip())

    async def fetch_repository_metadata(self, owner: str, repo: str) -> dict[str, Any]:
        settings = get_settings()
        if not settings.github_token:
            return {
                "configured": False,
                "error": "GITHUB_TOKEN is not configured; cannot query authenticated GitHub API.",
            }
        headers = {
            "Authorization": f"Bearer {settings.github_token}",
            "Accept": "application/vnd.github+json",
        }
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(
                f"{settings.github_api_url.rstrip('/')}/repos/{owner}/{repo}",
                headers=headers,
            )
            return {
                "configured": True,
                "status_code": resp.status_code,
                "data": resp.json() if resp.status_code < 400 else None,
                "error": None if resp.status_code < 400 else resp.text[:400],
            }

    def prepare_pull_request_proposal(
        self,
        project_id: str,
        *,
        branch_name: str,
        title: str,
        body: str,
    ) -> DevOpsActionProposal:
        return DevOpsActionProposal(
            project_id=project_id,
            action_type="github_pull_request",
            target=branch_name,
            requires_approval=True,
            deployment_status=DeploymentStatus.PREPARED,
            details={
                "branch_name": branch_name,
                "title": title,
                "body": body,
                "github_token_configured": self.is_configured(),
                "note": "PR payload prepared only; human approval is required before pushing or opening a PR.",
            },
        )
