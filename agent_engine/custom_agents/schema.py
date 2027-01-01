"""Validated Pydantic schemas for backend multi-step custom agents (REQ-47)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

ALLOWED_CUSTOM_TOOLS: frozenset[str] = frozenset(
    {
        "read_file",
        "list_files",
        "parse_pytest_report",
        "parse_file_blocks",
        "analyze_traceback",
    }
)


class CustomAgentStep(BaseModel):
    """Single step inside a declarative multi-step custom agent workflow."""

    id: str = Field(min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    type: Literal["llm", "tool", "mcp", "condition"]
    description: str = ""
    # llm fields
    prompt: str = ""
    system_prompt: str | None = None
    provider: str | None = None
    model: str | None = None
    temperature: float = Field(default=0.1, ge=0.0, le=2.0)
    # tool fields
    tool_name: str | None = None
    arguments: dict[str, Any] = Field(default_factory=dict)
    # mcp fields
    server: str | None = None
    # condition fields
    source_step: str | None = None
    operator: Literal["equals", "contains", "not_empty"] = "not_empty"
    value: str = ""
    on_true: str | None = None
    on_false: str | None = None
    # execution controls
    next_step: str | None = None
    timeout_seconds: float = Field(default=60.0, gt=0.0, le=300.0)
    max_retries: int = Field(default=0, ge=0, le=3)

    @model_validator(mode="after")
    def _validate_step_fields(self) -> CustomAgentStep:
        if self.type == "llm" and not self.prompt.strip():
            raise ValueError(f"llm step '{self.id}' requires a non-empty prompt.")
        if self.type == "tool":
            if not self.tool_name or self.tool_name not in ALLOWED_CUSTOM_TOOLS:
                raise ValueError(
                    f"tool step '{self.id}' uses unsupported tool '{self.tool_name}'. "
                    f"Allowed: {', '.join(sorted(ALLOWED_CUSTOM_TOOLS))}."
                )
        if self.type == "mcp" and (not self.server or not self.tool_name):
            raise ValueError(f"mcp step '{self.id}' requires both 'server' and 'tool_name'.")
        if self.type == "condition" and not self.source_step:
            raise ValueError(f"condition step '{self.id}' requires 'source_step'.")
        return self


class CustomAgentDefinition(BaseModel):
    """Declarative multi-step agent definition runnable through AgentRegistry & LangGraph."""

    agent_id: str = Field(min_length=1, max_length=80, pattern=r"^[a-zA-Z0-9_-]+$")
    name: str = Field(min_length=1, max_length=120)
    description: str = ""
    steps: list[CustomAgentStep] = Field(min_length=1, max_length=20)
    capabilities: list[str] = Field(default_factory=list)
    depends_on: list[str] = Field(default_factory=list)
    run_after: list[str] = Field(default_factory=list)
    supports_parallel: bool = True
    requires_approval: bool = False
    timeout_seconds: int = Field(default=120, ge=1, le=600)
    max_total_steps: int = Field(default=30, ge=1, le=50)

    @model_validator(mode="after")
    def _validate_graph(self) -> CustomAgentDefinition:
        ids = [s.id for s in self.steps]
        if len(ids) != len(set(ids)):
            raise ValueError("Custom agent step IDs must be unique.")
        if self.agent_id in self.depends_on or self.agent_id in self.run_after:
            raise ValueError("Custom agent cannot depend on or run after itself.")
        valid = set(ids)
        for step in self.steps:
            for label, target in (
                ("next_step", step.next_step),
                ("on_true", step.on_true),
                ("on_false", step.on_false),
            ):
                if target is None:
                    continue
                if target == step.id:
                    raise ValueError(f"Step '{step.id}' cannot reference itself via {label}.")
                if target not in valid:
                    raise ValueError(
                        f"Step '{step.id}' references unknown step '{target}' via {label}."
                    )
            if step.source_step is not None and step.source_step not in valid:
                raise ValueError(
                    f"Condition step '{step.id}' references unknown source_step "
                    f"'{step.source_step}'."
                )
        return self
