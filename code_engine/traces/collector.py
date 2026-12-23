"""Execution trace collection helper storing genuine stdout/stderr/frame payloads."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ExecutionTrace:
    project_id: str
    command: str
    exit_code: int
    stdout: str
    stderr: str
    duration_seconds: float
