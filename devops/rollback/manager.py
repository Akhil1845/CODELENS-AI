"""Monitoring, structured logging, and rollback proposal helpers."""

from __future__ import annotations

from shared.enums import DeploymentStatus
from shared.schemas import DevOpsActionProposal


def prepare_rollback_proposal(
    project_id: str, *, target_revision: str, environment: str = "staging"
) -> DevOpsActionProposal:
    """Create an approval-gated rollback proposal."""
    return DevOpsActionProposal(
        project_id=project_id,
        action_type="rollback",
        target=f"{environment}:{target_revision}",
        requires_approval=True,
        deployment_status=DeploymentStatus.PREPARED,
        details={
            "target_revision": target_revision,
            "environment": environment,
            "note": "Rollback prepared only; requires explicit operator approval.",
        },
    )
