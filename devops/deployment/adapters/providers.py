"""Concrete deployment plan adapters supporting Docker and cloud/database targets."""

from __future__ import annotations

from typing import Any

from devops.deployment.iac_configs import SUPPORTED_PROVIDERS, normalize_provider_name
from devops.deployment.providers.base import DeploymentProviderAdapter
from shared.enums import DeploymentStatus
from shared.schemas import DevOpsActionProposal


class DockerDeploymentAdapter(DeploymentProviderAdapter):
    @property
    def provider_name(self) -> str:
        return "docker"

    def prepare_plan(
        self,
        project_id: str,
        *,
        environment: str = "staging",
        config_preview: dict[str, Any] | None = None,
    ) -> DevOpsActionProposal:
        details: dict[str, Any] = {
            "provider": self.provider_name,
            "environment": environment,
            "commands": ["docker compose build", "docker compose up -d"],
            "deployed": False,
            "note": "Plan prepared only; no live containers launched automatically.",
        }
        if config_preview:
            details["config_preview"] = config_preview
        return DevOpsActionProposal(
            project_id=project_id,
            action_type="deploy_docker_compose",
            target=environment,
            requires_approval=True,
            deployment_status=DeploymentStatus.PREPARED,
            details=details,
        )


class CloudPlatformAdapter(DeploymentProviderAdapter):
    def __init__(self, provider: str) -> None:
        self._provider = normalize_provider_name(provider)

    @property
    def provider_name(self) -> str:
        return self._provider

    def prepare_plan(
        self,
        project_id: str,
        *,
        environment: str = "staging",
        config_preview: dict[str, Any] | None = None,
    ) -> DevOpsActionProposal:
        is_supported = self._provider in SUPPORTED_PROVIDERS
        details: dict[str, Any] = {
            "provider": self._provider,
            "supported_provider": is_supported,
            "environment": environment,
            "credentials_required": True,
            "deployed": False,
            "note": (
                "Provider credentials and explicit human approval are required before deployment. "
                "No live deployment was executed."
            ),
        }
        if config_preview:
            details["config_preview"] = config_preview
        return DevOpsActionProposal(
            project_id=project_id,
            action_type=f"deploy_{self._provider}",
            target=environment,
            requires_approval=True,
            deployment_status=DeploymentStatus.PREPARED,
            details=details,
        )
