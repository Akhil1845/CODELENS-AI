"""Common agent contract and base abstraction shared across CodeLens AI."""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from shared.enums import AgentStatus
from shared.schemas import EvidenceItem, Finding, utc_now


class AgentInput(BaseModel):
    """Standard input payload delivered to every specialist agent."""

    project_id: str
    task_id: str
    instruction: str
    project_path: str | None = None
    context: dict[str, Any] = Field(default_factory=dict)
    parameters: dict[str, Any] = Field(default_factory=dict)
    timeout_seconds: int = Field(default=60, ge=1, le=600)
    correlation_id: str | None = None


class AgentOutput(BaseModel):
    """Standard output envelope returned by every specialist agent."""

    agent_id: str
    status: AgentStatus
    project_id: str
    task_id: str | None = None
    findings: list[Finding] = Field(default_factory=list)
    evidence: list[EvidenceItem] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    execution_time: float = 0.0
    summary: str = ""
    artifacts: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)


class AgentDescriptor(BaseModel):
    """Registry metadata describing a specialist agent and its capabilities."""

    agent_id: str
    name: str
    description: str
    owner_module: str
    input_schema: dict[str, Any] = Field(
        default_factory=lambda: AgentInput.model_json_schema()
    )
    output_schema: dict[str, Any] = Field(
        default_factory=lambda: AgentOutput.model_json_schema()
    )
    required_tools: list[str] = Field(default_factory=list)
    timeout_seconds: int = Field(default=60, ge=1, le=600)
    supports_parallel: bool = False
    depends_on: list[str] = Field(default_factory=list)
    # Soft ordering: run after these agents *if* they are in the same plan (never auto-added).
    run_after: list[str] = Field(default_factory=list)
    # When True, any workflow plan containing this agent pauses at the approval gate.
    requires_approval: bool = False


class BaseAgent(ABC):
    """Abstract base class implemented by all CodeLens AI specialist agents."""

    @property
    @abstractmethod
    def descriptor(self) -> AgentDescriptor:
        """Return immutable descriptor metadata for registry inspection."""

    @abstractmethod
    async def run(self, agent_input: AgentInput) -> AgentOutput:
        """Execute specialist agent logic and return structured evidence-backed output."""

    async def execute(self, agent_input: AgentInput) -> AgentOutput:
        """Wrapper enforcing timing, standard error capture, and metadata provenance."""
        start = time.perf_counter()
        try:
            output = await self.run(agent_input)
            elapsed = round(time.perf_counter() - start, 4)
            return output.model_copy(
                update={
                    "agent_id": self.descriptor.agent_id,
                    "project_id": agent_input.project_id,
                    "task_id": agent_input.task_id,
                    "execution_time": elapsed,
                    "metadata": {
                        **output.metadata,
                        "task_id": agent_input.task_id,
                        "correlation_id": agent_input.correlation_id,
                        "owner_module": self.descriptor.owner_module,
                    },
                }
            )
        except Exception as exc:
            elapsed = round(time.perf_counter() - start, 4)
            return AgentOutput(
                agent_id=self.descriptor.agent_id,
                status=AgentStatus.FAILED,
                project_id=agent_input.project_id,
                task_id=agent_input.task_id,
                errors=[f"{type(exc).__name__}: {exc}"],
                execution_time=elapsed,
                summary=f"Agent '{self.descriptor.agent_id}' failed during execution.",
                metadata={
                    "task_id": agent_input.task_id,
                    "correlation_id": agent_input.correlation_id,
                    "owner_module": self.descriptor.owner_module,
                },
            )
