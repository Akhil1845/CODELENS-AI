"""Tests for DevOps repository inspection and approval-gated proposals."""

from pathlib import Path

from devops.service import DevOpsService
from shared.enums import DeploymentStatus


def test_devops_inspect_and_approval_gated_proposals(tmp_path: Path) -> None:
    (tmp_path / "Dockerfile").write_text("FROM python:3.12-slim\n", encoding="utf-8")
    service = DevOpsService()
    info = service.inspect_repository("proj_ops_1", tmp_path)
    assert info["docker"]["dockerfiles"] == ["Dockerfile"]

    pr = service.prepare_pull_request_proposal(
        "proj_ops_1",
        branch_name="feature/devops-ci",
        title="Add CI workflow",
        body="Prepared PR body",
    )
    assert pr.requires_approval is True
    assert pr.deployment_status == DeploymentStatus.PREPARED

    deploy = service.prepare_deployment_plan("proj_ops_1", "docker", environment="production")
    assert deploy.requires_approval is True
    assert deploy.deployment_status == DeploymentStatus.PREPARED
