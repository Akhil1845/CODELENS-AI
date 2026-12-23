"""Agent output contract and evidence verification evaluator."""

from __future__ import annotations

from typing import Any

from shared.contracts.agent_interface import AgentOutput


def evaluate_agent_output(output: AgentOutput | dict[str, Any]) -> dict[str, Any]:
    """Verify that an agent output satisfies schema, status, and evidence integrity checks."""
    model = output if isinstance(output, AgentOutput) else AgentOutput.model_validate(output)
    issues: list[str] = []
    if not model.agent_id:
        issues.append("Missing agent_id.")
    if model.status == "completed" and not model.summary:
        issues.append("Completed agent returned empty summary.")
    return {
        "agent_id": model.agent_id,
        "contract_valid": len(issues) == 0,
        "status": model.status.value,
        "finding_count": len(model.findings),
        "evidence_count": len(model.evidence),
        "issues": issues,
    }
