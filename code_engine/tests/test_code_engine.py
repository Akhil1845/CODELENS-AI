"""Tests for Code Engine AST analysis, trace parsing, and sandbox isolation enforcement."""

from pathlib import Path

from code_engine.sandbox.docker_runner import DockerSandboxRunner
from code_engine.service import CodeEngineService
from shared.enums import EvidenceStatus
from shared.schemas import ExecutionRequest


def test_code_engine_ast_and_traceback(tmp_path: Path) -> None:
    (tmp_path / "module.py").write_text(
        "def branching(a: int, b: int) -> int:\n"
        "    if a > 0:\n"
        "        for i in range(b):\n"
        "            if i % 2 == 0:\n"
        "                a += i\n"
        "    try:\n"
        "        return a\n"
        "    except:\n"
        "        return 0\n",
        encoding="utf-8",
    )
    service = CodeEngineService()
    report = service.analyze_project("proj_code_1", tmp_path)
    assert report.files_analyzed == 1
    assert any(s.name == "branching" and s.complexity >= 4 for s in report.symbols)
    assert any(f.category == "code_quality" for f in report.findings)

    tb = (
        "Traceback (most recent call last):\n"
        '  File "module.py", line 7, in branching\n'
        "    return a / 0\n"
        "ZeroDivisionError: division by zero\n"
    )
    parsed = service.analyze_traceback(tb)
    assert parsed["exception_type"] == "ZeroDivisionError"
    assert parsed["frames"][0]["line"] == 7


def test_sandbox_never_executes_untrusted_code_on_host_when_docker_absent() -> None:
    runner = DockerSandboxRunner()
    docker_ok, _ = runner.is_docker_available()
    if not docker_ok:
        res = runner.execute(
            ExecutionRequest(project_id="proj_code_1", language="python", code="print(123)")
        )
        assert res.executed is False
        assert res.status == EvidenceStatus.BLOCKED



def test_python_trace_harness_and_bug_reproducer(tmp_path: Path) -> None:
    from code_engine.execution.executor import CodeExecutor
    from code_engine.traces.python_tracer import build_trace_harness, parse_trace_output
    from shared.schemas import ExecutionResult

    harness = build_trace_harness("x = 2\ny = x + 3\nprint(y)\n", max_steps=50)
    assert "sys.settrace" in harness

    parsed = parse_trace_output(
        '{"steps": [{"step": 1, "event": "line", "line": 1, "locals": {"x": 2}}], "stdout": "5\\n", "error": null}'
    )
    assert len(parsed["steps"]) == 1
    assert parsed["stdout"] == "5\n"

    class _FakeExecutor(CodeExecutor):
        def run(self, request: ExecutionRequest, project_path: Path | None = None) -> ExecutionResult:
            return ExecutionResult(
                project_id=request.project_id,
                executed=True,
                exit_code=1,
                stdout="",
                stderr=(
                    "Traceback (most recent call last):\n"
                    '  File "_sandbox_entry.py", line 1, in <module>\n'
                    "ZeroDivisionError: division by zero\n"
                ),
                status=EvidenceStatus.RUNTIME_VERIFIED,
                sandbox_backend="docker",
            )

    service = CodeEngineService(executor=_FakeExecutor())
    repro = service.reproduce_bug(
        project_id="proj_code_2",
        project_path=tmp_path,
        bug_description="Division by zero in calculator",
        reproduction_code="print(1 / 0)",
    )
    assert repro["reproduced"] is True
    assert repro["status"] == EvidenceStatus.RUNTIME_VERIFIED.value
    assert repro["exception_type"] == "ZeroDivisionError"
    assert "def test_reproduced_bug" in (repro["minimal_test_draft"] or "")



def test_polyglot_ast_and_patch_approval_lifecycle(tmp_path: Path) -> None:
    from code_engine.ast.polyglot import parse_polyglot_symbols
    from code_engine.debugger.patch_manager import (
        apply_approved_patch,
        propose_patch,
        rollback_patch,
    )
    from shared.exceptions import SecurityBoundaryError

    ts_syms = parse_polyglot_symbols(
        "app.ts",
        "export async function fetchItems(flag: boolean) {\n  if (flag) { return 1; }\n  return 0;\n}\n",
        ".ts",
    )
    assert any(s.name == "fetchItems" and s.complexity >= 2 for s in ts_syms)

    java_syms = parse_polyglot_symbols(
        "Main.java",
        "public class Main {\n  public static int add(int a, int b) {\n    return a + b;\n  }\n}\n",
        ".java",
    )
    assert any(s.name == "Main" for s in java_syms)
    assert any(s.name == "add" for s in java_syms)

    target = tmp_path / "calc.py"
    target.write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
    proposal = propose_patch(
        project_id="proj_patch_1",
        project_path=tmp_path,
        file_path="calc.py",
        proposed_content="def add(a, b):\n    return a + b\n",
        reason="Fix addition operator",
    )
    assert "+    return a + b" in proposal["diff"]

    try:
        apply_approved_patch(
            patch_id=proposal["patch_id"],
            project_id="proj_patch_1",
            project_path=tmp_path,
            approved=False,
        )
        raise AssertionError("Expected SecurityBoundaryError when approved=False")
    except SecurityBoundaryError:
        pass

    applied = apply_approved_patch(
        patch_id=proposal["patch_id"],
        project_id="proj_patch_1",
        project_path=tmp_path,
        approved=True,
    )
    assert applied["status"] == "applied"
    assert "a + b" in target.read_text(encoding="utf-8")

    rolled = rollback_patch(
        patch_id=proposal["patch_id"],
        project_id="proj_patch_1",
        project_path=tmp_path,
    )
    assert rolled["status"] == "rolled_back"
    assert "a - b" in target.read_text(encoding="utf-8")



def test_js_trace_harness_builds_instrumented_script() -> None:
    from code_engine.traces.js_tracer import build_js_trace_harness

    script = build_js_trace_harness("const a = 1;\nconst b = a + 2;\nconsole.log(b);\n", max_steps=25)
    assert "_snap(" in script
    assert "console.log" in script
