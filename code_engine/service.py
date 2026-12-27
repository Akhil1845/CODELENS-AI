"""Central Code Engine service implementing CodeEngineProtocol."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from code_engine.analyzer.static_analyzer import analyze_workspace_code
from code_engine.debugger.reproducer import reproduce_bug_in_sandbox
from code_engine.debugger.trace_parser import parse_stack_trace
from code_engine.execution.executor import CodeExecutor
from code_engine.traces.js_tracer import build_js_trace_harness, is_js_trace_language
from code_engine.traces.python_tracer import build_trace_harness, parse_trace_output
from shared.enums import EvidenceStatus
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

    def trace_sandboxed(
        self,
        request: ExecutionRequest,
        *,
        project_path: Path | str | None = None,
        max_steps: int = 200,
    ) -> dict:
        validate_project_id(request.project_id)
        lang_key = request.language.strip().lower()
        if not request.code:
            return {
                "project_id": request.project_id,
                "executed": False,
                "status": EvidenceStatus.NOT_IMPLEMENTED.value,
                "steps": [],
                "stdout": "",
                "error": "Line-by-line tracing requires inline code.",
            }

        if lang_key == "python":
            harness_code = build_trace_harness(request.code, max_steps=max_steps)
            exec_lang = "python"
        elif is_js_trace_language(lang_key):
            harness_code = build_js_trace_harness(request.code, max_steps=max_steps)
            exec_lang = "javascript"
        else:
            return {
                "project_id": request.project_id,
                "executed": False,
                "status": EvidenceStatus.NOT_IMPLEMENTED.value,
                "steps": [],
                "stdout": "",
                "error": f"Step-by-step tracing is implemented for Python and JavaScript; '{request.language}' supports full sandbox execution only.",
            }

        harness_req = ExecutionRequest(
            project_id=request.project_id,
            language=exec_lang,
            code=harness_code,
            timeout_seconds=request.timeout_seconds,
            network_disabled=True,
        )
        resolved = Path(project_path).resolve() if project_path else None
        exec_result = self.executor.run(harness_req, project_path=resolved)
        if not exec_result.executed:
            return {
                "project_id": request.project_id,
                "executed": False,
                "status": exec_result.status.value,
                "steps": [],
                "stdout": exec_result.stdout,
                "error": exec_result.error_message or exec_result.stderr,
            }
        parsed = parse_trace_output(exec_result.stdout)
        return {
            "project_id": request.project_id,
            "executed": True,
            "status": EvidenceStatus.RUNTIME_VERIFIED.value,
            "steps": parsed["steps"],
            "stdout": parsed["stdout"],
            "error": parsed["error"],
        }

    def reproduce_bug(
        self,
        *,
        project_id: str,
        project_path: Path | str,
        bug_description: str,
        reproduction_code: str | None = None,
        entrypoint: str | None = None,
        expected_output: str | None = None,
    ) -> dict:
        pid = validate_project_id(project_id)
        return reproduce_bug_in_sandbox(
            project_id=pid,
            project_path=Path(project_path).resolve(),
            bug_description=bug_description,
            reproduction_code=reproduction_code,
            entrypoint=entrypoint,
            expected_output=expected_output,
            executor=self.executor,
        )


@lru_cache(maxsize=1)
def get_code_engine() -> CodeEngineService:
    return CodeEngineService()
