"""Human approval checkpoint gate for sensitive workflows and agent actions."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from shared.enums import ApprovalStatus

SENSITIVE_ACTION_TYPES: frozenset[str] = frozenset(
    {
        "production_deploy",
        "destructive_git",
        "apply_code_patch",
        "github_push",
    }
)


class ApprovalDecision(BaseModel):
    """Explicit human decision supplied to approve or reject a gated workflow."""

    approved: bool
    actor: str | None = None
    reason: str | None = None


class ApprovalGateResult(BaseModel):
    """Structured result of evaluating whether a workflow requires human approval."""

    action_type: str
    requires_approval: bool
    status: ApprovalStatus
    reason: str = ""
    triggered_by: list[str] = Field(default_factory=list)
    decision: ApprovalDecision | None = None


def requires_human_approval(
    action_type: str, context: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Determine whether an action requires explicit human approval.

    Preserves the backward-compatible dict shape with ``action_type``,
    ``requires_approval``, and ``status`` keys while also providing ``reason``.
    """
    ctx = context or {}
    reasons: list[str] = []
    if action_type in SENSITIVE_ACTION_TYPES:
        reasons.append(f"sensitive_action:{action_type}")
    if ctx.get("environment") == "production":
        reasons.append("environment:production")
    if ctx.get("require_approval") is True:
        reasons.append("explicit_require_approval")

    needs = len(reasons) > 0
    return {
        "action_type": action_type,
        "requires_approval": needs,
        "status": ApprovalStatus.PENDING.value if needs else ApprovalStatus.APPROVED.value,
        "reason": "; ".join(reasons) if reasons else "No approval gate triggered.",
    }


def _extract_decision(parameters: dict[str, Any]) -> ApprovalDecision | None:
    raw = parameters.get("approval_decision")
    if isinstance(raw, ApprovalDecision):
        return raw
    if isinstance(raw, dict) and "approved" in raw:
        return ApprovalDecision.model_validate(raw)
    if parameters.get("approval_granted") is True:
        return ApprovalDecision(approved=True, actor=parameters.get("approved_by"))
    if parameters.get("approval_granted") is False:
        return ApprovalDecision(
            approved=False,
            actor=parameters.get("approved_by"),
            reason=parameters.get("approval_reason"),
        )
    return None


def evaluate_workflow_approval(
    plan: list[str],
    parameters: dict[str, Any] | None = None,
    *,
    agents_requiring_approval: list[str] | None = None,
) -> ApprovalGateResult:
    """Evaluate pre-execution approval requirements for a planned workflow.

    Read-only inspection workflows (including inspecting Dockerfiles/CI configs via
    ``devops``) proceed without blocking unless a sensitive action, production
    environment, deployment execution flag, or explicit ``require_approval=True``
    is requested.
    """
    params = parameters or {}
    requested_action = str(params.get("action_type") or "").strip()
    triggered: list[str] = []

    if requested_action in SENSITIVE_ACTION_TYPES:
        triggered.append(f"sensitive_action:{requested_action}")
    if params.get("environment") == "production":
        triggered.append("environment:production")
    if params.get("require_approval") is True:
        triggered.append("explicit_require_approval")
    if params.get("deploy_execute") is True and "devops" in plan:
        triggered.append("deploy_execute:devops")
    for aid in agents_requiring_approval or []:
        if aid in plan:
            triggered.append(f"agent_requires_approval:{aid}")

    action_type = requested_action or (
        "production_deploy"
        if params.get("environment") == "production" or params.get("deploy_execute") is True
        else "workflow_execution"
    )
    if not triggered:
        return ApprovalGateResult(
            action_type=action_type,
            requires_approval=False,
            status=ApprovalStatus.APPROVED,
            reason="No sensitive or approval-gated action requested.",
            triggered_by=[],
        )

    decision = _extract_decision(params)
    if decision is not None:
        return ApprovalGateResult(
            action_type=action_type,
            requires_approval=True,
            status=ApprovalStatus.APPROVED if decision.approved else ApprovalStatus.REJECTED,
            reason=(
                decision.reason
                or (
                    "Explicit human approval granted."
                    if decision.approved
                    else "Explicit human approval rejected."
                )
            ),
            triggered_by=triggered,
            decision=decision,
        )

    return ApprovalGateResult(
        action_type=action_type,
        requires_approval=True,
        status=ApprovalStatus.PENDING,
        reason=f"Human approval required ({', '.join(triggered)}).",
        triggered_by=triggered,
    )
