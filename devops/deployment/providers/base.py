"""Deployment provider base abstraction."""

from __future__ import annotations

from abc import ABC, abstractmethod

from shared.schemas import DevOpsActionProposal


class DeploymentProviderAdapter(ABC):
    """Contract for deployment target adapters (always approval-gated for live deploys)."""

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Target deployment provider name."""

    @abstractmethod
    def prepare_plan(self, project_id: str, *, environment: str = "staging") -> DevOpsActionProposal:
        """Generate an auditable deployment plan without executing live mutations."""
