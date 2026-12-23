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
