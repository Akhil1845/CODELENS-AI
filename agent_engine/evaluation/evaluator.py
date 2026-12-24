"""Agent output contract, evidence integrity, and workflow evaluation helpers."""

from __future__ import annotations

from collections import Counter
from typing import Any

from pydantic import ValidationError as PydanticValidationError

from shared.contracts.agent_interface import AgentOutput
from shared.enums import AgentStatus


def evaluate_agent_output(output: AgentOutput | dict[str, Any]) -> dict[str, Any]:
    """Verify that an agent output satisfies schema, status, and evidence integrity checks.

    Never raises on malformed agent dictionaries; instead reports ``contract_valid=False``
    with explicit issue messages so orchestration errors remain visible.
    """
    try:
        model = output if isinstance(output, AgentOutput) else AgentOutput.model_validate(output)
    except PydanticValidationError as exc:
        raw_id = output.get("agent_id", "") if isinstance(output, dict) else ""
        raw_status = output.get("status", "unknown") if isinstance(output, dict) else "unknown"
        return {
            "agent_id": str(raw_id),
            "contract_valid": False,
            "status": str(raw_status),
            "finding_count": 0,
            "evidence_count": 0,
            "error_count": 1,
            "execution_time": 0.0,
            "findings_without_evidence": 0,
            "issues": [f"AgentOutput schema validation failed: {exc.errors()[0]['msg']}"],
            "warnings": [],
        }

    issues: list[str] = []
    warnings: list[str] = []

    if not model.agent_id:
        issues.append("Missing agent_id.")
    if model.execution_time < 0:
        issues.append("Negative execution_time reported.")
    if model.status == AgentStatus.COMPLETED and not model.summary.strip():
        issues.append("Completed agent returned empty summary.")

    if model.status in {AgentStatus.FAILED, AgentStatus.BLOCKED} and not model.errors:
        warnings.append(f"Agent reported status '{model.status.value}' without error details.")
    if model.status == AgentStatus.COMPLETED and model.errors:
        warnings.append("Agent reported status 'completed' while also recording errors.")

    findings_without_evidence = sum(1 for finding in model.findings if not finding.evidence)
    if findings_without_evidence > 0:
        warnings.append(
            f"{findings_without_evidence} finding(s) do not include attached evidence items."
        )

    return {
        "agent_id": model.agent_id,
        "contract_valid": len(issues) == 0,
        "status": model.status.value,
        "finding_count": len(model.findings),
        "evidence_count": len(model.evidence),
        "error_count": len(model.errors),
        "execution_time": model.execution_time,
        "findings_without_evidence": findings_without_evidence,
        "attempts": int(model.metadata.get("attempts", 1)),
        "timed_out": bool(model.metadata.get("timed_out", False)),
        "issues": issues,
        "warnings": warnings,
    }


def evaluate_workflow(
    agent_outputs: dict[str, dict[str, Any]],
    execution_logs: list[dict[str, Any]] | None = None,
    *,
    total_execution_time: float = 0.0,
) -> dict[str, Any]:
    """Aggregate contract evaluations and execution telemetry across a workflow run."""
    logs = execution_logs or []
    status_counts: Counter[str] = Counter()
    contract_valid_count = 0
    contract_invalid_count = 0
    total_findings = 0
    total_evidence = 0
    total_errors = 0
    timeout_count = 0
    retry_count = sum(1 for entry in logs if entry.get("event") == "agent_retry_scheduled")

    for output in agent_outputs.values():
        ev = output.get("evaluation") or evaluate_agent_output(output)
        status_counts[str(ev.get("status", "unknown"))] += 1
        if ev.get("contract_valid"):
            contract_valid_count += 1
        else:
            contract_invalid_count += 1
        total_findings += int(ev.get("finding_count", 0))
        total_evidence += int(ev.get("evidence_count", 0))
        total_errors += int(ev.get("error_count", 0))
        if ev.get("timed_out"):
            timeout_count += 1

    return {
        "agents_executed": len(agent_outputs),
        "status_counts": dict(status_counts),
        "contract_valid_count": contract_valid_count,
        "contract_invalid_count": contract_invalid_count,
        "total_findings": total_findings,
        "total_evidence": total_evidence,
        "total_errors": total_errors,
        "retry_count": retry_count,
        "timeout_count": timeout_count,
        "total_execution_time": round(total_execution_time, 4),
        "execution_event_count": len(logs),
    }
