"""Isolated bug reproduction workflow using sandboxed execution and stack trace analysis."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from code_engine.debugger.trace_parser import parse_stack_trace
from code_engine.execution.executor import CodeExecutor
from shared.enums import EvidenceStatus
from shared.schemas import ExecutionRequest


def reproduce_bug_in_sandbox(
    *,
    project_id: str,
    project_path: Path,
    bug_description: str,
    reproduction_code: str | None = None,
    entrypoint: str | None = None,
    expected_output: str | None = None,
    executor: CodeExecutor | None = None,
) -> dict[str, Any]:
    """Attempt to reproduce a reported bug strictly inside the isolated Docker sandbox."""
    runner = executor or CodeExecutor()
    req = ExecutionRequest(
        project_id=project_id,
        language="python",
        code=reproduction_code,
        entrypoint=entrypoint,
        timeout_seconds=10,
        network_disabled=True,
    )
    exec_result = runner.run(req, project_path=project_path)

    if not exec_result.executed:
        return {
            "project_id": project_id,
            "reproduced": False,
            "status": exec_result.status.value,
            "bug_description": bug_description,
            "stdout": exec_result.stdout,
            "stderr": exec_result.stderr,
            "exit_code": exec_result.exit_code,
            "frames": [],
            "exception_type": None,
            "exception_message": exec_result.error_message,
            "expected_output": expected_output,
            "actual_output": exec_result.stdout,
            "minimal_test_draft": None,
        }

    parsed_trace = parse_stack_trace(exec_result.stderr)
    output_mismatch = (
        expected_output is not None
        and exec_result.stdout.strip() != expected_output.strip()
    )
    reproduced = (exec_result.exit_code not in (0, None)) or output_mismatch

    test_draft = None
    if reproduced:
        snippet = (reproduction_code or f"# Execute entrypoint: {entrypoint}").strip()
        indented = "\n    ".join(snippet.splitlines())
        test_draft = (
            "def test_reproduced_bug():\n"
            f'    """Reproduction for: {bug_description[:120]}"""\n'
            f"    {indented}\n"
        )

    return {
        "project_id": project_id,
        "reproduced": reproduced,
        "status": (
            EvidenceStatus.RUNTIME_VERIFIED.value
            if reproduced
            else EvidenceStatus.NOT_DETECTED.value
        ),
        "bug_description": bug_description,
        "stdout": exec_result.stdout,
        "stderr": exec_result.stderr,
        "exit_code": exec_result.exit_code,
        "frames": parsed_trace["frames"],
        "exception_type": parsed_trace["exception_type"],
        "exception_message": parsed_trace["exception_message"],
        "expected_output": expected_output,
        "actual_output": exec_result.stdout,
        "minimal_test_draft": test_draft,
    }
