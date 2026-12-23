"""Isolated Docker sandbox runner enforcing network, CPU, memory, and timeout caps."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from backend.app.core.config import get_settings
from shared.enums import EvidenceStatus
from shared.schemas import ExecutionRequest, ExecutionResult
from shared.utilities import safe_resolve_path


class DockerSandboxRunner:
    """Executes untrusted snippets/entrypoints strictly inside ephemeral Docker containers."""

    def is_docker_available(self) -> tuple[bool, str]:
        docker_bin = shutil.which("docker")
        if not docker_bin:
            return False, "Docker CLI binary not found on PATH."
        try:
            proc = subprocess.run(  # noqa: S603
                [docker_bin, "info", "--format", "{{.ServerVersion}}"],
                capture_output=True,
                text=True,
                timeout=4,
                check=False,
            )
            if proc.returncode == 0:
                return True, f"Docker daemon reachable (server {proc.stdout.strip()})."
            return False, proc.stderr.strip() or "Docker daemon is not running."
        except Exception as exc:
            return False, f"Docker check failed: {type(exc).__name__}: {exc}"

    def execute(
        self, request: ExecutionRequest, *, project_path: Path | None = None
    ) -> ExecutionResult:
        settings = get_settings()
        if not settings.sandbox_enabled:
            return ExecutionResult(
                project_id=request.project_id,
                executed=False,
                status=EvidenceStatus.BLOCKED,
                sandbox_backend="docker",
                error_message="Sandbox execution is disabled by configuration.",
            )

        if request.language.lower() != "python":
            return ExecutionResult(
                project_id=request.project_id,
                executed=False,
                status=EvidenceStatus.NOT_IMPLEMENTED,
                sandbox_backend="docker",
                error_message=f"Sandbox currently implements Python execution; '{request.language}' is not implemented.",
            )

        docker_ok, docker_msg = self.is_docker_available()
        if not docker_ok:
            return ExecutionResult(
                project_id=request.project_id,
                executed=False,
                status=EvidenceStatus.BLOCKED,
                sandbox_backend="docker",
                error_message=f"Refusing host execution because Docker sandbox is unavailable: {docker_msg}",
            )

        timeout = min(request.timeout_seconds, settings.sandbox_timeout_seconds)
        start = time.perf_counter()

        with tempfile.TemporaryDirectory(prefix="codelens_sbx_") as tmpdir:
            mount_dir = Path(tmpdir)
            if request.code is not None:
                script_file = mount_dir / "_sandbox_entry.py"
                script_file.write_text(request.code, encoding="utf-8")
                container_target = "/workspace/_sandbox_entry.py"
                host_mount = str(mount_dir)
            elif request.entrypoint and project_path:
                safe_entry = safe_resolve_path(project_path, request.entrypoint)
                if not safe_entry.exists():
                    return ExecutionResult(
                        project_id=request.project_id,
                        executed=False,
                        status=EvidenceStatus.NOT_DETECTED,
                        sandbox_backend="docker",
                        error_message=f"Entrypoint not found: {request.entrypoint}",
                    )
                rel_entry = safe_entry.relative_to(Path(project_path).resolve()).as_posix()
                container_target = f"/workspace/{rel_entry}"
                host_mount = str(Path(project_path).resolve())
            else:
                return ExecutionResult(
                    project_id=request.project_id,
                    executed=False,
                    status=EvidenceStatus.BLOCKED,
                    sandbox_backend="docker",
                    error_message="Provide either inline 'code' or a valid 'entrypoint' within project_path.",
                )

            docker_bin = shutil.which("docker") or "docker"
            cmd = [
                docker_bin,
                "run",
                "--rm",
                "--read-only",
                "--cap-drop=ALL",
                "--security-opt=no-new-privileges",
                f"--memory={settings.sandbox_memory_limit}",
                f"--cpus={settings.sandbox_cpu_limit}",
                "--pids-limit=64",
            ]
            if request.network_disabled and settings.sandbox_network_disabled:
                cmd.append("--network=none")
            cmd.extend(
                [
                    "-v",
                    f"{host_mount}:/workspace:ro",
                    "-w",
                    "/workspace",
                    settings.sandbox_docker_image,
                    "python",
                    container_target,
                ]
            )

            try:
                proc = subprocess.run(  # noqa: S603
                    cmd,
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                    check=False,
                )
                elapsed = round(time.perf_counter() - start, 4)
                return ExecutionResult(
                    project_id=request.project_id,
                    executed=True,
                    status=EvidenceStatus.RUNTIME_VERIFIED,
                    exit_code=proc.returncode,
                    stdout=proc.stdout[:16000],
                    stderr=proc.stderr[:16000],
                    execution_time_seconds=elapsed,
                    sandbox_backend="docker",
                )
            except subprocess.TimeoutExpired:
                elapsed = round(time.perf_counter() - start, 4)
                return ExecutionResult(
                    project_id=request.project_id,
                    executed=True,
                    status=EvidenceStatus.BLOCKED,
                    execution_time_seconds=elapsed,
                    sandbox_backend="docker",
                    error_message=f"Execution timed out after {timeout}s.",
                )
