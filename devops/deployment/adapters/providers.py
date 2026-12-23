"""Concrete deployment plan adapters (Docker Compose, Render, Vercel)."""

from __future__ import annotations

from devops.deployment.providers.base import DeploymentProviderAdapter
from shared.enums import DeploymentStatus
from shared.schemas import DevOpsActionProposal


class DockerDeploymentAdapter(DeploymentProviderAdapter):
    @property
    def provider_name(self) -> str:
        return "docker"

    def prepare_plan(self, project_id: str, *, environment: str = "staging") -> DevOpsActionProposal:
        return DevOpsActionProposal(
            project_id=project_id,
            action_type="deploy_docker_compose",
            target=environment,
            requires_approval=True,
            deployment_status=DeploymentStatus.PREPARED,
            details={
                "provider": self.provider_name,
                "environment": environment,
                "commands": ["docker compose build", "docker compose up -d"],
                "note": "Plan prepared only; no live containers launched automatically.",
            },
        )


class CloudPlatformAdapter(DeploymentProviderAdapter):
    def __init__(self, provider: str) -> None:
        self._provider = provider

    @property
    def provider_name(self) -> str:
        return self._provider

    def prepare_plan(self, project_id: str, *, environment: str = "staging") -> DevOpsActionProposal:
        return DevOpsActionProposal(
            project_id=project_id,
            action_type=f"deploy_{self._provider}",
            target=environment,
            requires_approval=True,
            deployment_status=DeploymentStatus.PREPARED,
            details={
                "provider": self._provider,
                "environment": environment,
                "credentials_required": True,
                "note": "Provider credentials and explicit human approval are required before deployment.",
            },
        )
