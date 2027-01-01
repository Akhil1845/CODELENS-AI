"""Shared helpers for specialist agents to consume domain modules cleanly."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from pathlib import Path
from typing import Any

from agent_engine.tools.shared_tools import SharedAgentToolbox, get_shared_toolbox
from shared.contracts.agent_interface import AgentDescriptor, AgentInput, AgentOutput, BaseAgent
from shared.enums import AgentStatus
from shared.schemas import EvidenceItem, Finding, IntelligenceReport


async def run_blocking[T](func: Callable[..., T], /, *args: Any, **kwargs: Any) -> T:
    """Run a synchronous domain-module call in a worker thread.

    Keeps the event loop free so orchestrator timeouts and parallel agents are honored
    even when the underlying module performs blocking filesystem or subprocess work.
    """
    return await asyncio.to_thread(func, *args, **kwargs)


class IntelligenceSubsetAgent(BaseAgent):
    """Parameterizable specialist agent extracting a verified slice from IntelligenceService."""

    def __init__(
        self,
        *,
        agent_id: str,
        name: str,
        description: str,
        owner_module: str,
        depends_on: list[str] | None = None,
        toolbox: SharedAgentToolbox | None = None,
    ) -> None:
        self._descriptor = AgentDescriptor(
            agent_id=agent_id,
            name=name,
            description=description,
            owner_module=owner_module,
            required_tools=["intelligence.analyze_project"],
            supports_parallel=bool(depends_on),
            depends_on=depends_on or [],
        )
        self.toolbox = toolbox or get_shared_toolbox()

    @property
    def descriptor(self) -> AgentDescriptor:
        return self._descriptor

    def has_cached_or_workspace(self, agent_input: AgentInput) -> bool:
        """Return True only if an IntelligenceReport is cached or project_path exists."""
        if isinstance(agent_input.context.get("intelligence_report"), dict):
            return True
        if not agent_input.project_path:
            return False
        return Path(agent_input.project_path).exists()

    def resolve_intelligence(self, agent_input: AgentInput) -> IntelligenceReport:
        cached = agent_input.context.get("intelligence_report")
        if isinstance(cached, dict):
            return IntelligenceReport.model_validate(cached)
        if not agent_input.project_path:
            raise ValueError("Missing project_path and no cached intelligence_report available.")
        path = Path(agent_input.project_path)
        if not path.exists():
            raise ValueError(f"Project path does not exist: {path}")
        return self.toolbox.intelligence.analyze_project(agent_input.project_id, path)


def flatten_evidence(matches: list[Any]) -> list[EvidenceItem]:
    items: list[EvidenceItem] = []
    for match in matches:
        items.extend(match.evidence)
    return items


def flatten_finding_evidence(findings: list[Finding]) -> list[EvidenceItem]:
    """Extract only EvidenceItems actually attached to Findings without fabricating any."""
    items: list[EvidenceItem] = []
    for finding in findings:
        items.extend(finding.evidence)
    return items


def upstream_output(agent_input: AgentInput, agent_id: str) -> dict[str, Any]:
    """Return an upstream agent output dict from workflow context if present."""
    outputs = agent_input.context.get("agent_outputs")
    if not isinstance(outputs, dict):
        return {}
    raw = outputs.get(agent_id)
    return raw if isinstance(raw, dict) else {}


def upstream_error_message(agent_input: AgentInput, agent_id: str) -> str | None:
    """Return a concise explanation if an upstream agent failed or was blocked."""
    out = upstream_output(agent_input, agent_id)
    if not out:
        return None
    status = str(out.get("status") or "")
    if status in {AgentStatus.FAILED.value, AgentStatus.BLOCKED.value, AgentStatus.CANCELLED.value}:
        errors = out.get("errors") or []
        detail = "; ".join(str(e) for e in errors) if isinstance(errors, list) else str(errors)
        return (
            f"Upstream agent '{agent_id}' finished with status '{status}'"
            + (f": {detail}" if detail else ".")
        )
    return None


def extract_llm_options(agent_input: AgentInput) -> dict[str, Any]:
    """Extract optional ModelRouter routing parameters supplied in AgentInput."""
    params = agent_input.parameters
    provider = params.get("provider")
    model = params.get("model")
    raw_temp = params.get("temperature")
    temperature = float(raw_temp) if isinstance(raw_temp, int | float) else 0.1
    allow_fallback = params.get("allow_fallback", True)
    offline = params.get("offline")
    return {
        "offline": bool(offline) if offline is not None else None,
        "provider": str(provider) if provider else None,
        "model": str(model) if model else None,
        "temperature": temperature,
        "allow_fallback": bool(allow_fallback),
        "timeout_seconds": float(agent_input.timeout_seconds),
        "project_id": agent_input.project_id,
        "task_id": agent_input.task_id,
    }


def llm_metering(llm_res: dict[str, Any]) -> dict[str, Any] | None:
    """Return the per-call metering payload attached by ModelRouter, if present."""
    metering = llm_res.get("metering")
    return metering if isinstance(metering, dict) else None


def missing_workspace_output(agent_id: str, agent_input: AgentInput) -> AgentOutput:
    return AgentOutput(
        agent_id=agent_id,
        status=AgentStatus.BLOCKED,
        project_id=agent_input.project_id,
        errors=["Missing or non-existent project_path."],
        summary=f"Agent '{agent_id}' blocked: project workspace directory unavailable.",
    )
