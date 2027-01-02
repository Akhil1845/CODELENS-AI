"""Task-complexity model profiles: map agent task types to configured provider/model routes."""

from __future__ import annotations

from typing import Literal

Complexity = Literal["simple", "code", "reasoning"]

TASK_COMPLEXITY: dict[str, Complexity] = {
    "project_analysis": "simple",
    "technology_detection": "simple",
    "documentation": "simple",
    "rag_assistant": "simple",
    "code_generation": "code",
    "project_generation": "code",
    "refactoring": "code",
    "testing": "code",
    "debugging": "reasoning",
    "code_review": "reasoning",
    "security": "reasoning",
    "architecture": "reasoning",
    "devops": "reasoning",
}


def complexity_for_task(task_type: str | None) -> Complexity | None:
    if not task_type:
        return None
    return TASK_COMPLEXITY.get(task_type)


def parse_route(spec: str | None) -> tuple[str, str | None] | None:
    """Parse ``"provider:model"`` (model may itself contain ``:``) or ``"provider"``."""
    if not spec or not spec.strip():
        return None
    provider, _, model = spec.strip().partition(":")
    provider = provider.strip().lower()
    if not provider:
        return None
    return provider, (model.strip() or None)
