"""Execution coordinator wrapping DockerSandboxRunner."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from code_engine.sandbox.docker_runner import DockerSandboxRunner
from shared.schemas import ExecutionRequest, ExecutionResult


class CodeExecutor:
    """Executes code strictly via isolated sandbox runner."""

    def __init__(self, runner: DockerSandboxRunner | None = None) -> None:
        self.runner = runner or DockerSandboxRunner()

    def run(
        self, request: ExecutionRequest, *, project_path: Path | None = None
    ) -> ExecutionResult:
        return self.runner.execute(request, project_path=project_path)

    def run_with_trace(
        self,
        request: ExecutionRequest,
        *,
        project_path: Path | None = None,
        capture_trace: bool = True,
        max_steps: int = 500,
    ) -> dict[str, Any]:
        return self.runner.execute_with_trace(
            request,
            project_path=project_path,
            capture_trace=capture_trace,
            max_steps=max_steps,
        )
