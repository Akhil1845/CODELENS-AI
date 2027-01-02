"""Comprehensive tests for multi-language AST, sandbox isolation, Two Sum tracing, and bug reproduction."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from backend.app.core.storage import FileStorageService
from backend.app.database.session import Base, create_db_engine, get_db, get_session_factory
from backend.app.dependencies.services import get_import_manager, get_project_service
from backend.app.main import create_app
from backend.app.models.entities import AnalysisReport, Approval, FindingRecord
from backend.app.projects.service import ProjectService
from backend.app.repository.service import RepositoryImportManager
from code_engine.debugger.bug_reproducer import (
    apply_patch_with_approval,
    reproduce_and_propose,
    rollback_patch,
)
from code_engine.debugger.trace_parser import compare_expected_actual, parse_stack_trace
from code_engine.sandbox.docker_runner import DockerSandboxRunner
from code_engine.service import CodeEngineService
from code_engine.traces.collector import extract_trace_payload
from code_engine.traces.gdb_tracer import parse_gdb_trace_output
from code_engine.traces.jdb_tracer import parse_jdb_trace_output
from code_engine.traces.node_tracer import build_node_trace_runner
from code_engine.traces.python_tracer import TRACE_MARKER, trace_python_source
from shared.enums import EvidenceStatus
from shared.exceptions import SecurityBoundaryError
from shared.schemas import ExecutionRequest


def test_multilang_ast_cycles_dead_code_and_maintainability(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text(
        "import b\n"
        "def alpha(x: int) -> int:\n"
        "    if x > 0:\n"
        "        return x + 1\n"
        "    return 0\n"
        "    unreachable = 42\n",
        encoding="utf-8",
    )
    (tmp_path / "b.py").write_text(
        "import a\n"
        "def beta() -> int:\n"
        "    return a.alpha(3)\n",
        encoding="utf-8",
    )
    (tmp_path / "service.ts").write_text(
        "import { helper } from './helper';\n"
        "export class UserService {\n"
        "  getUser(id: number): number {\n"
        "    if (id > 0) {\n"
        "      return helper(id);\n"
        "    }\n"
        "    return 0;\n"
        "    const dead = 1;\n"
        "  }\n"
        "}\n",
        encoding="utf-8",
    )
    (tmp_path / "helper.ts").write_text(
        "export function helper(n: number): number {\n"
        "  return n * 2;\n"
        "}\n",
        encoding="utf-8",
    )
    (tmp_path / "Main.java").write_text(
        "import java.util.List;\n"
        "public class Main {\n"
        "  public static int compute(int x) {\n"
        "    if (x > 1) { return x; }\n"
        "    return 0;\n"
        "  }\n"
        "}\n",
        encoding="utf-8",
    )
    (tmp_path / "algo.cpp").write_text(
        "#include <iostream>\n"
        "int add(int a, int b) {\n"
        "  return a + b;\n"
        "}\n",
        encoding="utf-8",
    )

    service = CodeEngineService()
    detailed = service.analyze_project_detailed("proj_multi_1", tmp_path)
    report = detailed["report"]

    assert report.files_analyzed == 6
    assert detailed["languages"]["python"] == 2
    assert detailed["languages"]["typescript"] == 2
    assert detailed["languages"]["java"] == 1
    assert detailed["languages"]["cpp"] == 1

    sym_names = {s.name for s in report.symbols}
    assert {"alpha", "beta", "UserService", "UserService.getUser", "helper", "Main", "Main.compute", "add"} <= sym_names

    assert len(detailed["circular_dependencies"]) >= 1
    assert any(f.category == "circular_dependency" for f in report.findings)
    assert any(f.category == "dead_code" for f in report.findings)
    assert any(c["callee"] in {"a.alpha", "helper"} for c in detailed["call_graph"])
    assert 0.0 < detailed["maintainability_score"] <= 100.0


def test_two_sum_real_sys_settrace_capture() -> None:
    two_sum_code = (
        "def two_sum(nums, target):\n"
        "    seen = {}\n"
        "    for i, num in enumerate(nums):\n"
        "        comp = target - num\n"
        "        if comp in seen:\n"
        "            return [seen[comp], i]\n"
        "        seen[num] = i\n"
        "    return []\n"
        "\n"
        "result = two_sum([2, 7, 11, 15], 9)\n"
        "print(result)\n"
    )
    trace = trace_python_source(two_sum_code)
    assert trace["exit_code"] == 0
    assert trace["stdout"].strip() == "[0, 1]"
    steps = trace["steps"]
    assert len(steps) >= 10

    two_sum_steps = [s for s in steps if s["function"] == "two_sum"]
    assert any("loop" in s["constructs"] for s in two_sum_steps)
    assert any("conditional" in s["constructs"] for s in two_sum_steps)
    assert any(
        s["locals"].get("seen", {}).get("kind") == "hashmap"
        and s["locals"].get("nums", {}).get("kind") == "array"
        for s in two_sum_steps
    )
    return_step = next(s for s in two_sum_steps if s["event"] == "return")
    assert return_step["return_value"]["kind"] == "array"
    assert [item["value"] for item in return_step["return_value"]["items"]] == [0, 1]


def test_sandbox_docker_isolation_flags_and_trace_parsing(tmp_path: Path, monkeypatch) -> None:
    runner = DockerSandboxRunner()
    ws_mount = str(tmp_path)
    cmd = runner.build_docker_command(
        docker_bin="docker",
        image="python:3.12-slim",
        host_mount=ws_mount,
        inner_cmd=["python", "/workspace/_sandbox_entry.py"],
        memory_limit="256m",
        cpu_limit="0.5",
        network_disabled=True,
    )
    assert "--rm" in cmd
    assert "--read-only" in cmd
    assert "--cap-drop=ALL" in cmd
    assert "--security-opt=no-new-privileges" in cmd
    assert "--network=none" in cmd
    assert "--memory=256m" in cmd
    assert "--cpus=0.5" in cmd
    assert "--pids-limit=64" in cmd
    assert f"{ws_mount}:/workspace:ro" in cmd

    # Simulate Docker CLI available and returning a real trace payload
    fake_payload = {
        "exit_code": 0,
        "stdout": "42\n",
        "stderr": "",
        "steps": [{"step": 1, "event": "line", "line": 1, "function": "<module>", "locals": {}}],
    }

    def fake_run(args, **_kwargs):
        if args[1] == "info":
            return subprocess.CompletedProcess(args, 0, stdout="27.0.0\n", stderr="")
        assert "--network=none" in args
        return subprocess.CompletedProcess(
            args, 0, stdout=f"42\n{TRACE_MARKER}{json.dumps(fake_payload)}\n", stderr=""
        )

    monkeypatch.setattr("code_engine.sandbox.docker_runner.shutil.which", lambda _name: "docker")
    monkeypatch.setattr("code_engine.sandbox.docker_runner.subprocess.run", fake_run)

    out = runner.execute_with_trace(
        ExecutionRequest(project_id="proj_sbx_1", language="python", code="print(42)"),
        capture_trace=True,
    )
    assert out["result"].executed is True
    assert out["result"].stdout.strip() == "42"
    assert out["trace_status"] == EvidenceStatus.RUNTIME_VERIFIED.value
    assert out["trace_backend"] == "sys.settrace"
    assert len(out["trace_steps"]) == 1


def test_multilang_trace_parser_and_bug_reproduction_lifecycle(tmp_path: Path) -> None:
    node_tb = (
        "TypeError: Cannot read properties of undefined\n"
        "    at processOrder (/app/orders.js:14:9)\n"
    )
    parsed_node = parse_stack_trace(node_tb)
    assert parsed_node["language"] == "javascript"
    assert parsed_node["frames"][0]["line"] == 14

    cmp = compare_expected_actual("10\n", "12\n")
    assert cmp["compared"] is True
    assert cmp["matches"] is False
    assert "-10" in cmp["diff"] and "+12" in cmp["diff"]

    ws = tmp_path / "repo"
    ws.mkdir()
    buggy_file = ws / "calc.py"
    original_src = "def divide(a, b):\n    return a / b\n"
    patched_src = "def divide(a, b):\n    return a / b if b != 0 else 0\n"
    buggy_file.write_text(original_src, encoding="utf-8")

    storage_dir = tmp_path / "sessions"
    session = reproduce_and_propose(
        project_id="proj_bug_1",
        project_path=ws,
        traceback_text='Traceback (most recent call last):\n  File "calc.py", line 2, in divide\n    return a / b\nZeroDivisionError: division by zero\n',
        target_file="calc.py",
        repro_code="1 / 0",
        proposed_patched_code=patched_src,
        storage_dir=storage_dir,
    )
    assert session["approval_status"] == "pending"
    assert "ZeroDivisionError" in session["minimal_failing_test"]
    assert "-    return a / b" in session["proposed_diff"]
    assert "+    return a / b if b != 0 else 0" in session["proposed_diff"]

    with pytest.raises(SecurityBoundaryError):
        apply_patch_with_approval(
            session_id=session["session_id"],
            project_path=ws,
            approved=False,
            storage_dir=storage_dir,
        )

    applied = apply_patch_with_approval(
        session_id=session["session_id"],
        project_path=ws,
        approved=True,
        storage_dir=storage_dir,
    )
    assert applied["patch_applied"] is True
    assert applied["rollback_available"] is True
    assert buggy_file.read_text(encoding="utf-8") == patched_src

    rolled = rollback_patch(
        session_id=session["session_id"],
        project_path=ws,
        storage_dir=storage_dir,
    )
    assert rolled["rolled_back"] is True
    assert buggy_file.read_text(encoding="utf-8") == original_src


def test_api_code_and_debugging_endpoints(tmp_path: Path) -> None:
    db_file = tmp_path / "api_test.sqlite"
    engine = create_db_engine(f"sqlite:///{db_file}")
    Base.metadata.create_all(bind=engine)
    session_factory = get_session_factory(engine)
    storage = FileStorageService(storage_root=tmp_path / "storage")

    app = create_app()

    def override_db():
        db: Session = session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_project_service] = lambda: ProjectService(storage)
    app.dependency_overrides[get_import_manager] = lambda: RepositoryImportManager(
        storage=storage, project_service=ProjectService(storage)
    )

    with TestClient(app) as client:
        reg = client.post(
            "/api/v1/auth/register",
            json={
                "email": "lalith@codelens.local",
                "full_name": "Lalith",
                "password": "StrongPassword123!",
            },
        )
        assert reg.status_code == 201
        token = reg.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        proj = client.post(
            "/api/v1/projects",
            headers=headers,
            json={
                "name": "CodeEngineTest",
                "source_type": "local_directory",
            },
        )
        assert proj.status_code == 201
        project_id = proj.json()["id"]
        workspace = Path(proj.json()["workspace_path"])
        workspace.mkdir(parents=True, exist_ok=True)
        (workspace / "app.py").write_text(
            "def greet(name: str) -> str:\n"
            "    try:\n"
            "        return f'hi {name}'\n"
            "    except:\n"
            "        return 'hi'\n",
            encoding="utf-8",
        )

        analyze_resp = client.post(
            "/api/v1/code/analyze",
            headers=headers,
            json={"project_id": project_id},
        )
        assert analyze_resp.status_code == 200
        data = analyze_resp.json()
        assert data["files_analyzed"] == 1
        assert data["languages"]["python"] == 1
        assert data["maintainability_score"] > 0

        exec_resp = client.post(
            "/api/v1/code/execute",
            headers=headers,
            json={"project_id": project_id, "language": "python", "code": "print(1)"},
        )
        assert exec_resp.status_code == 200
        assert "trace_status" in exec_resp.json()

        repro_resp = client.post(
            "/api/v1/debugging/reproduce",
            headers=headers,
            json={
                "project_id": project_id,
                "target_file": "app.py",
                "traceback_text": 'Traceback (most recent call last):\n  File "app.py", line 2, in greet\n    return f"hi {name}"\nValueError: bad name\n',
                "proposed_patched_code": "def greet(name: str) -> str:\n    return f'hello {name}'\n",
            },
        )
        assert repro_resp.status_code == 200
        session_id = repro_resp.json()["session_id"]

        deny_resp = client.post(
            "/api/v1/debugging/apply-patch",
            headers=headers,
            json={"project_id": project_id, "session_id": session_id, "approved": False},
        )
        assert deny_resp.status_code == 403

        apply_resp = client.post(
            "/api/v1/debugging/apply-patch",
            headers=headers,
            json={"project_id": project_id, "session_id": session_id, "approved": True},
        )
        assert apply_resp.status_code == 200
        assert apply_resp.json()["patch_applied"] is True

        rb_resp = client.post(
            "/api/v1/debugging/rollback",
            headers=headers,
            json={"project_id": project_id, "session_id": session_id},
        )
        assert rb_resp.status_code == 200
        assert rb_resp.json()["rolled_back"] is True

    with session_factory() as db:
        reports = db.query(AnalysisReport).filter(AnalysisReport.project_id == project_id).all()
        report_types = {r.report_type for r in reports}
        assert {"code_analysis", "bug_reproduction"} <= report_types
        findings = db.query(FindingRecord).filter(FindingRecord.project_id == project_id).all()
        assert len(findings) >= 1
        approvals = db.query(Approval).filter(Approval.project_id == project_id).all()
        assert len(approvals) == 1
        assert approvals[0].action_type == "bug_patch"
        assert approvals[0].status == "rolled_back"
        assert approvals[0].details.get("patch_applied") is True
        assert approvals[0].details.get("rolled_back") is True


def test_gdb_and_jdb_trace_parsers() -> None:
    gdb_raw = (
        "Breakpoint 1, main () at /workspace/_sandbox_entry.cpp:4\n"
        "x = 5\n"
        "main () at /workspace/_sandbox_entry.cpp:5\n"
        "x = 10\n"
        "sum: 10\n"
    )
    gdb_out, gdb_steps = parse_gdb_trace_output(gdb_raw, "_sandbox_entry.cpp")
    assert len(gdb_steps) == 2
    assert gdb_steps[0]["line"] == 4
    assert gdb_steps[1]["locals"]["x"]["value"] == "10"
    assert "sum: 10" in gdb_out

    jdb_raw = (
        'Step completed: "thread=main", Main.main(), line=3 bci=0\n'
        "a = 7\n"
        'Step completed: "thread=main", Main.main(), line=4 bci=4\n'
        "a = 14\n"
    )
    _, jdb_steps = parse_jdb_trace_output(jdb_raw)
    assert len(jdb_steps) == 2
    assert jdb_steps[0]["function"] == "Main.main"
    assert jdb_steps[1]["locals"]["a"]["value"] == "14"


def test_typescript_real_node_inspector_trace(tmp_path: Path, monkeypatch) -> None:
    node_bin = shutil.which("node")
    assert node_bin is not None, "Node.js binary is required for TypeScript inspector trace test."

    ts_file = tmp_path / "two_sum.ts"
    ts_file.write_text(
        "function add(a: number, b: number): number {\n"
        "  const sum: number = a + b;\n"
        "  return sum;\n"
        "}\n"
        "const out: number = add(3, 4);\n"
        "console.log(out);\n",
        encoding="utf-8",
    )
    runner_js = build_node_trace_runner(str(ts_file), is_typescript=True, max_steps=100)
    proc = subprocess.run(  # noqa: S603
        [node_bin, "-e", runner_js],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert proc.returncode == 0
    stdout, steps, exit_code = extract_trace_payload(proc.stdout)
    assert exit_code == 0
    assert stdout.strip() == "7"
    assert len(steps) >= 4
    assert any(
        s["function"] == "add"
        and s["locals"].get("a", {}).get("value") == 3
        and s["locals"].get("sum", {}).get("value") == 7
        for s in steps
    )

    # Also verify DockerSandboxRunner selects node:22-alpine and node:inspector for TypeScript
    runner = DockerSandboxRunner()

    def fake_run(args, **_kwargs):
        if args[1] == "info":
            return subprocess.CompletedProcess(args, 0, stdout="27.0.0\n", stderr="")
        assert "node:22-alpine" in args
        assert "--network=none" in args
        return subprocess.CompletedProcess(args, 0, stdout=proc.stdout, stderr="")

    monkeypatch.setattr("code_engine.sandbox.docker_runner.shutil.which", lambda _name: "docker")
    monkeypatch.setattr("code_engine.sandbox.docker_runner.subprocess.run", fake_run)

    sbx_out = runner.execute_with_trace(
        ExecutionRequest(
            project_id="proj_ts_1",
            language="typescript",
            code=ts_file.read_text(encoding="utf-8"),
        ),
        capture_trace=True,
    )
    assert sbx_out["result"].executed is True
    assert sbx_out["trace_backend"] == "node:inspector"
    assert sbx_out["trace_status"] == EvidenceStatus.RUNTIME_VERIFIED.value
    assert len(sbx_out["trace_steps"]) >= 4
