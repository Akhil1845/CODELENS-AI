"""Central Code Engine service implementing CodeEngineProtocol."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

from code_engine.analyzer.static_analyzer import (
    analyze_workspace_code,
    analyze_workspace_detailed,
)
from code_engine.debugger.bug_reproducer import (
    apply_patch_with_approval,
    reproduce_and_propose,
    rollback_patch,
)
from code_engine.debugger.trace_parser import parse_stack_trace
from code_engine.execution.executor import CodeExecutor
from shared.schemas import CodeAnalysisReport, ExecutionRequest, ExecutionResult
from shared.utilities import validate_project_id


class CodeEngineService:
    """Facade exposing AST analysis, debugging trace parsing, bug reproduction, and sandbox execution."""

    def __init__(self, executor: CodeExecutor | None = None) -> None:
        self.executor = executor or CodeExecutor()

    def analyze_project(self, project_id: str, project_path: Path | str) -> CodeAnalysisReport:
        pid = validate_project_id(project_id)
        return analyze_workspace_code(pid, project_path)

    def analyze_project_detailed(
        self, project_id: str, project_path: Path | str
    ) -> dict[str, Any]:
        pid = validate_project_id(project_id)
        return analyze_workspace_detailed(pid, project_path)

    def execute_sandboxed(
        self, request: ExecutionRequest, project_path: Path | str | None = None
    ) -> ExecutionResult:
        validate_project_id(request.project_id)
        resolved = Path(project_path).resolve() if project_path else None
        return self.executor.run(request, project_path=resolved)

    def execute_sandboxed_with_trace(
        self,
        request: ExecutionRequest,
        project_path: Path | str | None = None,
        *,
        capture_trace: bool = True,
        max_steps: int = 500,
    ) -> dict[str, Any]:
        validate_project_id(request.project_id)
        resolved = Path(project_path).resolve() if project_path else None
        return self.executor.run_with_trace(
            request,
            project_path=resolved,
            capture_trace=capture_trace,
            max_steps=max_steps,
        )

    def analyze_traceback(self, traceback_text: str) -> dict[str, Any]:
        return parse_stack_trace(traceback_text)

    def reproduce_bug(
        self,
        *,
        project_id: str,
        project_path: Path | str,
        traceback_text: str = "",
        error_description: str = "",
        target_file: str | None = None,
        repro_code: str | None = None,
        language: str = "python",
        expected_output: str | None = None,
        actual_output: str | None = None,
        proposed_patched_code: str | None = None,
    ) -> dict[str, Any]:
        pid = validate_project_id(project_id)
        return reproduce_and_propose(
            project_id=pid,
            project_path=Path(project_path).resolve(),
            traceback_text=traceback_text,
            error_description=error_description,
            target_file=target_file,
            repro_code=repro_code,
            language=language,
            expected_output=expected_output,
            actual_output=actual_output,
            proposed_patched_code=proposed_patched_code,
            runner=self.executor.runner,
        )

    def apply_bug_patch(
        self,
        *,
        session_id: str,
        project_path: Path | str,
        approved: bool,
        patched_content_override: str | None = None,
    ) -> dict[str, Any]:
        return apply_patch_with_approval(
            session_id=session_id,
            project_path=Path(project_path).resolve(),
            approved=approved,
            patched_content_override=patched_content_override,
            runner=self.executor.runner,
        )

    def rollback_bug_patch(
        self, *, session_id: str, project_path: Path | str
    ) -> dict[str, Any]:
        return rollback_patch(
            session_id=session_id,
            project_path=Path(project_path).resolve(),
        )


@lru_cache(maxsize=1)
def get_code_engine() -> CodeEngineService:
    return CodeEngineService()
