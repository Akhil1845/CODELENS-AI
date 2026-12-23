"""Sandboxed automated test runner (never runs untrusted repository tests unsandboxed)."""

from __future__ import annotations

import re
import shutil
import subprocess
import time
from pathlib import Path

from backend.app.core.config import get_settings
from code_engine.sandbox.docker_runner import DockerSandboxRunner
from shared.constants import IGNORED_DIRECTORIES
from shared.enums import EvidenceStatus
from shared.schemas import TestRunReport


def _discover_pytest_files(project_path: Path) -> list[str]:
    tests: list[str] = []
    if not project_path.exists():
        return tests
    for item in project_path.rglob("*.py"):
        if any(part in IGNORED_DIRECTORIES for part in item.parts):
            continue
        if item.name.startswith("test_") or item.name.endswith("_test.py") or "tests" in item.parts:
            tests.append(item.relative_to(project_path).as_posix())
    return sorted(tests)


def run_sandboxed_project_tests(project_id: str, project_path: Path) -> TestRunReport:
    """Execute project tests strictly inside Docker sandbox when available."""
    test_files = _discover_pytest_files(project_path)
    if not test_files:
        return TestRunReport(
            project_id=project_id,
            runner="pytest",
            executed=False,
            status=EvidenceStatus.NOT_DETECTED,
            output="No pytest test files discovered in project workspace.",
        )

    runner = DockerSandboxRunner()
    docker_ok, docker_msg = runner.is_docker_available()
    if not docker_ok:
        return TestRunReport(
            project_id=project_id,
            runner="pytest",
            executed=False,
            status=EvidenceStatus.BLOCKED,
            output=(
                f"Discovered {len(test_files)} test file(s), but execution is blocked because "
                f"Docker sandbox is unavailable: {docker_msg}"
            ),
        )

    settings = get_settings()
    docker_bin = shutil.which("docker") or "docker"
    start = time.perf_counter()
    cmd = [
        docker_bin,
        "run",
        "--rm",
        "--network=none",
        f"--memory={settings.sandbox_memory_limit}",
        f"--cpus={settings.sandbox_cpu_limit}",
        "-v",
        f"{project_path.resolve()}:/workspace:ro",
        "-w",
        "/workspace",
        settings.sandbox_docker_image,
        "pytest",
        "-q",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=False)  # noqa: S603
        elapsed = round(time.perf_counter() - start, 4)
        combined = (proc.stdout + "\n" + proc.stderr).strip()
        passed = _extract_count(combined, r"(\d+)\s+passed")
        failed = _extract_count(combined, r"(\d+)\s+failed")
        skipped = _extract_count(combined, r"(\d+)\s+skipped")
        return TestRunReport(
            project_id=project_id,
            runner="pytest",
            executed=True,
            status=EvidenceStatus.RUNTIME_VERIFIED,
            total=passed + failed + skipped,
            passed=passed,
            failed=failed,
            skipped=skipped,
            exit_code=proc.returncode,
            output=combined[:16000],
            duration_seconds=elapsed,
        )
    except Exception as exc:
        elapsed = round(time.perf_counter() - start, 4)
        return TestRunReport(
            project_id=project_id,
            runner="pytest",
            executed=False,
            status=EvidenceStatus.BLOCKED,
            output=f"Sandboxed test execution failed: {exc}",
            duration_seconds=elapsed,
        )


def _extract_count(output: str, pattern: str) -> int:
    m = re.search(pattern, output)
    return int(m.group(1)) if m else 0
