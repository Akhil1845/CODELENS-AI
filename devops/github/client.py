"""GitHub API integration client reading token strictly from environment settings."""

from __future__ import annotations

import re
from typing import Any

import httpx

from backend.app.core.config import get_settings
from devops.ci_cd.inspector import analyze_ci_logs, mask_sensitive_log_data
from devops.health.checker import validate_external_url
from shared.enums import DeploymentStatus
from shared.schemas import DevOpsActionProposal

_REPO_SLUG_RE = re.compile(r"^[A-Za-z0-9._-]{1,100}$")


def _validate_owner_repo(owner: str, repo: str) -> str | None:
    if not _REPO_SLUG_RE.match(owner or "") or owner in {".", ".."}:
        return "Invalid GitHub repository owner."
    if not _REPO_SLUG_RE.match(repo or "") or repo in {".", ".."}:
        return "Invalid GitHub repository name."
    return None


class GitHubClient:
    """Interfaces with GitHub REST API and prepares approval-gated PR proposals."""

    def is_configured(self) -> bool:
        return bool(get_settings().github_token.strip())

    def _headers(self) -> dict[str, str]:
        settings = get_settings()
        return {
            "Authorization": f"Bearer {settings.github_token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    def _unconfigured_response(self) -> dict[str, Any]:
        return {
            "configured": False,
            "error": "GITHUB_TOKEN is not configured; cannot query authenticated GitHub API.",
        }

    async def _api_get(self, path: str, *, params: dict[str, Any] | None = None) -> dict[str, Any]:
        settings = get_settings()
        if not settings.github_token.strip():
            return self._unconfigured_response()
        base = settings.github_api_url.rstrip("/")
        url = f"{base}{path}"
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=False) as client:
            resp = await client.get(url, headers=self._headers(), params=params)
            if resp.status_code >= 400:
                return {
                    "configured": True,
                    "status_code": resp.status_code,
                    "data": None,
                    "error": mask_sensitive_log_data(resp.text[:400]),
                }
            return {
                "configured": True,
                "status_code": resp.status_code,
                "data": resp.json(),
                "error": None,
            }

    async def fetch_repository_metadata(self, owner: str, repo: str) -> dict[str, Any]:
        err = _validate_owner_repo(owner, repo)
        if err:
            return {"configured": self.is_configured(), "error": err, "data": None}
        return await self._api_get(f"/repos/{owner}/{repo}")

    async def list_workflows(self, owner: str, repo: str) -> dict[str, Any]:
        """List GitHub Actions workflows for an authorized repository."""
        err = _validate_owner_repo(owner, repo)
        if err:
            return {"configured": self.is_configured(), "error": err, "workflows": []}
        result = await self._api_get(f"/repos/{owner}/{repo}/actions/workflows")
        if result.get("error") or not result.get("configured"):
            return {**result, "workflows": []}
        workflows = [
            {
                "id": wf.get("id"),
                "name": wf.get("name"),
                "path": wf.get("path"),
                "state": wf.get("state"),
                "html_url": wf.get("html_url"),
            }
            for wf in (result["data"] or {}).get("workflows", [])
        ]
        return {"configured": True, "status_code": result["status_code"], "workflows": workflows, "error": None}

    async def list_workflow_runs(
        self,
        owner: str,
        repo: str,
        *,
        workflow_id: int | str | None = None,
        branch: str | None = None,
        status: str | None = None,
        per_page: int = 20,
    ) -> dict[str, Any]:
        """List workflow runs with optional workflow, branch, and status filters."""
        err = _validate_owner_repo(owner, repo)
        if err:
            return {"configured": self.is_configured(), "error": err, "runs": []}
        params: dict[str, Any] = {"per_page": max(1, min(per_page, 50))}
        if branch:
            params["branch"] = branch
        if status:
            params["status"] = status
        path = (
            f"/repos/{owner}/{repo}/actions/workflows/{workflow_id}/runs"
            if workflow_id is not None
            else f"/repos/{owner}/{repo}/actions/runs"
        )
        result = await self._api_get(path, params=params)
        if result.get("error") or not result.get("configured"):
            return {**result, "runs": []}
        runs = [
            {
                "id": run.get("id"),
                "name": run.get("name"),
                "head_branch": run.get("head_branch"),
                "head_sha": str(run.get("head_sha") or "")[:12],
                "status": run.get("status"),
                "conclusion": run.get("conclusion"),
                "event": run.get("event"),
                "created_at": run.get("created_at"),
                "updated_at": run.get("updated_at"),
                "html_url": run.get("html_url"),
            }
            for run in (result["data"] or {}).get("workflow_runs", [])
        ]
        return {"configured": True, "status_code": result["status_code"], "runs": runs, "error": None}

    async def list_run_jobs(self, owner: str, repo: str, run_id: int) -> dict[str, Any]:
        """List jobs and steps for a specific GitHub Actions workflow run."""
        err = _validate_owner_repo(owner, repo)
        if err:
            return {"configured": self.is_configured(), "error": err, "jobs": []}
        result = await self._api_get(f"/repos/{owner}/{repo}/actions/runs/{int(run_id)}/jobs")
        if result.get("error") or not result.get("configured"):
            return {**result, "jobs": []}
        jobs = [
            {
                "id": job.get("id"),
                "name": job.get("name"),
                "status": job.get("status"),
                "conclusion": job.get("conclusion"),
                "started_at": job.get("started_at"),
                "completed_at": job.get("completed_at"),
                "steps": [
                    {
                        "name": s.get("name"),
                        "status": s.get("status"),
                        "conclusion": s.get("conclusion"),
                        "number": s.get("number"),
                    }
                    for s in job.get("steps", [])
                ],
                "html_url": job.get("html_url"),
            }
            for job in (result["data"] or {}).get("jobs", [])
        ]
        return {"configured": True, "status_code": result["status_code"], "jobs": jobs, "error": None}

    async def fetch_job_logs(
        self,
        owner: str,
        repo: str,
        job_id: int,
        *,
        job_name: str | None = None,
        analyze: bool = True,
    ) -> dict[str, Any]:
        """Fetch raw GitHub Actions job logs, mask secrets, and optionally classify failures."""
        err = _validate_owner_repo(owner, repo)
        if err:
            return {"configured": self.is_configured(), "error": err, "logs": None}
        settings = get_settings()
        if not settings.github_token.strip():
            return {**self._unconfigured_response(), "logs": None}

        base = settings.github_api_url.rstrip("/")
        url = f"{base}/repos/{owner}/{repo}/actions/jobs/{int(job_id)}/logs"
        async with httpx.AsyncClient(timeout=15.0, follow_redirects=False) as client:
            resp = await client.get(url, headers=self._headers())
            if resp.is_redirect and resp.headers.get("location"):
                redirect_url = str(resp.url.join(resp.headers["location"]))
                ok, ssrf_err, _ = validate_external_url(redirect_url, allow_http=False)
                if not ok:
                    return {
                        "configured": True,
                        "status_code": resp.status_code,
                        "error": f"Blocked log redirect target: {ssrf_err}",
                        "logs": None,
                    }
                # Do NOT forward GitHub Authorization header to signed blob storage redirects.
                resp = await client.get(redirect_url)

            if resp.status_code >= 400:
                return {
                    "configured": True,
                    "status_code": resp.status_code,
                    "error": mask_sensitive_log_data(resp.text[:400]),
                    "logs": None,
                }

            raw_logs = resp.text[:250_000]
            masked_logs = mask_sensitive_log_data(raw_logs)
            payload: dict[str, Any] = {
                "configured": True,
                "status_code": resp.status_code,
                "job_id": int(job_id),
                "secrets_redacted": masked_logs != raw_logs,
                "logs": masked_logs,
                "error": None,
            }
            if analyze:
                payload["analysis"] = analyze_ci_logs(raw_logs, job_name=job_name)
            return payload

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
