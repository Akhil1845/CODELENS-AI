"""Central Code Engine service implementing CodeEngineProtocol."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from code_engine.analyzer.static_analyzer import analyze_workspace_code
from code_engine.debugger.trace_parser import parse_stack_trace
from code_engine.execution.executor import CodeExecutor
from shared.schemas import CodeAnalysisReport, ExecutionRequest, ExecutionResult
from shared.utilities import validate_project_id


class CodeEngineService:
    """Facade exposing AST analysis, debugging trace parsing, and sandbox execution."""

    def __init__(self, executor: CodeExecutor | None = None) -> None:
        self.executor = executor or CodeExecutor()

    def analyze_project(self, project_id: str, project_path: Path | str) -> CodeAnalysisReport:
        pid = validate_project_id(project_id)
        return analyze_workspace_code(pid, project_path)

    def execute_sandboxed(
        self, request: ExecutionRequest, project_path: Path | str | None = None
    ) -> ExecutionResult:
        validate_project_id(request.project_id)
        resolved = Path(project_path).resolve() if project_path else None
        return self.executor.run(request, project_path=resolved)

    def analyze_traceback(self, traceback_text: str) -> dict:
        return parse_stack_trace(traceback_text)


@lru_cache(maxsize=1)
def get_code_engine() -> CodeEngineService:
    return CodeEngineService()
