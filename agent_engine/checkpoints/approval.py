"""Human approval checkpoint gate for sensitive agent actions."""

from __future__ import annotations

from typing import Any

from shared.enums import ApprovalStatus

SENSITIVE_ACTION_TYPES: frozenset[str] = frozenset(
    {
        "production_deploy",
        "destructive_git",
        "apply_code_patch",
        "github_push",
    }
)


def requires_human_approval(action_type: str, context: dict[str, Any] | None = None) -> dict[str, Any]:
    """Determine whether an action requires explicit human approval."""
    needs = action_type in SENSITIVE_ACTION_TYPES or bool((context or {}).get("environment") == "production")
    return {
        "action_type": action_type,
        "requires_approval": needs,
        "status": ApprovalStatus.PENDING.value if needs else ApprovalStatus.APPROVED.value,
    }
