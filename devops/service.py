"""Central DevOps and GitHub service implementing DevOpsServiceProtocol."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

from devops.browser_testing.playwright_runner import check_playwright_capability
from devops.ci_cd.inspector import inspect_cicd_workflows
from devops.deployment.adapters.providers import CloudPlatformAdapter, DockerDeploymentAdapter
from devops.docker.inspector import inspect_docker_setup
from devops.git.inspector import inspect_local_git_repo
from devops.github.client import GitHubClient
from devops.health.checker import probe_http_health
from devops.rollback.manager import prepare_rollback_proposal
from shared.schemas import DevOpsActionProposal
from shared.utilities import validate_project_id


class DevOpsService:
    """Coordinates safe DevOps inspection, PR preparation, and deployment planning."""

    def __init__(self) -> None:
        self.github = GitHubClient()
        self.docker_adapter = DockerDeploymentAdapter()

    def inspect_repository(self, project_id: str, project_path: Path | str) -> dict[str, Any]:
        pid = validate_project_id(project_id)
        root = Path(project_path).resolve()
        return {
            "project_id": pid,
            "git": inspect_local_git_repo(root),
            "docker": inspect_docker_setup(root),
            "ci_cd": inspect_cicd_workflows(root),
            "github_token_configured": self.github.is_configured(),
            "playwright": check_playwright_capability(),
        }

    def prepare_pull_request_proposal(
        self,
        project_id: str,
        *,
        branch_name: str,
        title: str,
        body: str,
    ) -> DevOpsActionProposal:
        pid = validate_project_id(project_id)
        return self.github.prepare_pull_request_proposal(
            pid, branch_name=branch_name, title=title, body=body
        )

    def prepare_deployment_plan(
        self,
        project_id: str,
        target_provider: str,
        *,
        environment: str = "staging",
    ) -> DevOpsActionProposal:
        pid = validate_project_id(project_id)
        if target_provider.lower() == "docker":
            return self.docker_adapter.prepare_plan(pid, environment=environment)
        return CloudPlatformAdapter(target_provider.lower()).prepare_plan(
            pid, environment=environment
        )

    def prepare_rollback(
        self, project_id: str, *, target_revision: str, environment: str = "staging"
    ) -> DevOpsActionProposal:
        pid = validate_project_id(project_id)
        return prepare_rollback_proposal(
            pid, target_revision=target_revision, environment=environment
        )

    async def check_endpoint_health(self, url: str) -> dict[str, Any]:
        return await probe_http_health(url)


@lru_cache(maxsize=1)
def get_devops_service() -> DevOpsService:
    return DevOpsService()
