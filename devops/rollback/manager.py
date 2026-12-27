"""Deployment history validation, approval gates, and rollback proposal helpers."""

from __future__ import annotations

import re
from typing import Any

from shared.enums import ApprovalStatus, DeploymentStatus
from shared.schemas import DevOpsActionProposal

_SAFE_REVISION_RE = re.compile(r"^[A-Za-z0-9._:/-]{1,128}$")
_VALID_STATUSES = {status.value for status in DeploymentStatus}
_PROD_ENVS = frozenset({"prod", "production"})
_HEALTHY_ROLLBACK_STATUSES = frozenset(
    {DeploymentStatus.HEALTHY.value, "succeeded", "deployed", "active"}
)


def is_production_environment(environment: str) -> bool:
    return environment.strip().lower() in _PROD_ENVS


def evaluate_approval_gate(
    action: str,
    environment: str,
    *,
    approval_status: str | None = None,
    approved_by: str | None = None,
) -> dict[str, Any]:
    """Enforce explicit human approval before production deployments or any rollback."""
    requires_approval = action == "rollback" or is_production_environment(environment)
    if not requires_approval:
        return {
            "allowed": True,
            "requires_approval": False,
            "action": action,
            "environment": environment,
            "reason": "Non-production action permitted without production approval gate.",
        }

    status_norm = (approval_status or "").strip().lower()
    approver = (approved_by or "").strip()
    if status_norm != ApprovalStatus.APPROVED.value or not approver:
        return {
            "allowed": False,
            "requires_approval": True,
            "action": action,
            "environment": environment,
            "status": DeploymentStatus.BLOCKED.value,
            "reason": (
                f"Explicit human approval (status='{ApprovalStatus.APPROVED.value}' and approver) "
                f"is required before executing '{action}' in '{environment}'."
            ),
        }

    return {
        "allowed": True,
        "requires_approval": True,
        "action": action,
        "environment": environment,
        "approved_by": approver,
        "reason": f"Explicit approval verified for '{action}' in '{environment}'.",
    }


def validate_deployment_history(history: list[dict[str, Any]]) -> dict[str, Any]:
    """Validate deployment history records for integrity and rollback readiness."""
    errors: list[str] = []
    warnings: list[str] = []
    seen_ids: set[str] = set()
    rollback_candidates: list[str] = []

    if not history:
        return {
            "valid": True,
            "total_records": 0,
            "rollback_candidates": [],
            "errors": [],
            "warnings": ["No deployment history records found."],
        }

    for idx, entry in enumerate(history):
        record_id = str(entry.get("id") or "").strip()
        if not record_id:
            errors.append(f"Record {idx}: missing deployment 'id'.")
        elif record_id in seen_ids:
            errors.append(f"Record {idx}: duplicate deployment id '{record_id}'.")
        else:
            seen_ids.add(record_id)

        for field in ("provider", "environment", "status"):
            if not str(entry.get(field) or "").strip():
                errors.append(f"Record {idx} ({record_id or 'unknown'}): missing '{field}'.")

        status = str(entry.get("status") or "").strip().lower()
        if status and status not in _VALID_STATUSES and status not in _HEALTHY_ROLLBACK_STATUSES:
            warnings.append(
                f"Record {idx} ({record_id or 'unknown'}): unrecognized status '{status}'."
            )

        if record_id and status in _HEALTHY_ROLLBACK_STATUSES:
            rollback_candidates.append(record_id)

        if is_production_environment(str(entry.get("environment") or "")) and not entry.get(
            "approval_id"
        ):
            warnings.append(
                f"Record {idx} ({record_id or 'unknown'}): production record lacks linked approval_id."
            )

    return {
        "valid": not errors,
        "total_records": len(history),
        "rollback_candidates": rollback_candidates,
        "errors": errors,
        "warnings": warnings,
    }


def validate_rollback_operation(
    project_id: str,
    *,
    target_revision: str,
    environment: str = "staging",
    history: list[dict[str, Any]] | None = None,
    approval_status: str | None = None,
    approved_by: str | None = None,
) -> dict[str, Any]:
    """Validate rollback target safety, history eligibility, and approval requirements."""
    errors: list[str] = []
    warnings: list[str] = []
    revision = (target_revision or "").strip()

    if not revision or not _SAFE_REVISION_RE.match(revision):
        errors.append("Invalid target_revision; must be 1-128 safe identifier characters.")

    if history is not None:
        match = next(
            (
                item
                for item in history
                if str(item.get("id") or "") == revision
                or str(item.get("revision") or "") == revision
            ),
            None,
        )
        if match is None:
            errors.append(
                f"Target revision '{revision}' was not found in deployment history for '{project_id}'."
            )
        else:
            status = str(match.get("status") or "").strip().lower()
            if status not in _HEALTHY_ROLLBACK_STATUSES:
                errors.append(
                    f"Target revision '{revision}' has status '{status}' and is not a verified healthy target."
                )

    gate = evaluate_approval_gate(
        "rollback",
        environment,
        approval_status=approval_status,
        approved_by=approved_by,
    )
    if not gate["allowed"]:
        warnings.append(gate["reason"])

    valid_target = not errors
    return {
        "valid": valid_target,
        "allowed_to_execute": valid_target and gate["allowed"],
        "requires_approval": gate["requires_approval"],
        "approval_gate": gate,
        "project_id": project_id,
        "environment": environment,
        "target_revision": revision,
        "status": (
            DeploymentStatus.PREPARED.value
            if (valid_target and gate["allowed"])
            else DeploymentStatus.BLOCKED.value
        ),
        "errors": errors,
        "warnings": warnings,
    }


def prepare_rollback_proposal(
    project_id: str, *, target_revision: str, environment: str = "staging"
) -> DevOpsActionProposal:
    """Create an approval-gated rollback proposal."""
    if not target_revision or not _SAFE_REVISION_RE.match(target_revision.strip()):
        raise ValueError("Invalid target_revision identifier.")
    rev = target_revision.strip()
    return DevOpsActionProposal(
        project_id=project_id,
        action_type="rollback",
        target=f"{environment}:{rev}",
        requires_approval=True,
        deployment_status=DeploymentStatus.PREPARED,
        details={
            "target_revision": rev,
            "environment": environment,
            "executed": False,
            "note": "Rollback prepared only; requires explicit operator approval.",
        },
    )
