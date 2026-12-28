"""Isolated Docker sandbox runner enforcing network, CPU, memory, and timeout caps."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from backend.app.core.config import get_settings
from shared.enums import EvidenceStatus
from shared.schemas import ExecutionRequest, ExecutionResult
from shared.utilities import safe_resolve_path


@dataclass(frozen=True)
class LanguageAdapter:
    """Extensible Docker execution adapter for a supported language."""

    default_filename: str
    image_override: str | None
    build_cmd: tuple[str, ...]
    needs_tmpfs: bool = False
    tmpfs_exec: bool = False


LANGUAGE_ADAPTERS: dict[str, LanguageAdapter] = {
    "python": LanguageAdapter(
        default_filename="_sandbox_entry.py",
        image_override=None,
        build_cmd=("python", "{target}"),
        needs_tmpfs=False,
    ),
    "javascript": LanguageAdapter(
        default_filename="_sandbox_entry.js",
        image_override="node:20-alpine",
        build_cmd=("node", "{target}"),
        needs_tmpfs=False,
    ),
    "node": LanguageAdapter(
        default_filename="_sandbox_entry.js",
        image_override="node:20-alpine",
        build_cmd=("node", "{target}"),
        needs_tmpfs=False,
    ),
    "java": LanguageAdapter(
        default_filename="Main.java",
        image_override="eclipse-temurin:21-jdk-alpine",
        build_cmd=("sh", "-c", "javac -d /tmp {target} && java -cp /tmp Main"),
        needs_tmpfs=True,
    ),
    "c": LanguageAdapter(
        default_filename="_sandbox_entry.c",
        image_override="gcc:14-bookworm",
        build_cmd=("sh", "-c", "gcc {target} -O2 -o /tmp/a.out && /tmp/a.out"),
        needs_tmpfs=True,
        tmpfs_exec=True,
    ),
    "cpp": LanguageAdapter(
        default_filename="_sandbox_entry.cpp",
        image_override="gcc:14-bookworm",
        build_cmd=("sh", "-c", "g++ {target} -std=c++17 -O2 -o /tmp/a.out && /tmp/a.out"),
        needs_tmpfs=True,
        tmpfs_exec=True,
    ),
    "c++": LanguageAdapter(
        default_filename="_sandbox_entry.cpp",
        image_override="gcc:14-bookworm",
        build_cmd=("sh", "-c", "g++ {target} -std=c++17 -O2 -o /tmp/a.out && /tmp/a.out"),
        needs_tmpfs=True,
        tmpfs_exec=True,
    ),
}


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

    def ensure_image(
        self,
        docker_bin: str,
        image: str,
        *,
        pull_timeout_seconds: int = 180,
        auto_pull: bool = True,
    ) -> tuple[bool, str]:
        """Ensure a sandbox image is present locally, pulling with its own timeout if enabled."""
        try:
            inspect_proc = subprocess.run(  # noqa: S603
                [docker_bin, "image", "inspect", image],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            if inspect_proc.returncode == 0:
                return True, f"Image '{image}' available locally."
        except Exception as exc:
            return False, f"Failed to inspect Docker image '{image}': {type(exc).__name__}: {exc}"

        if not auto_pull:
            return False, f"Sandbox image '{image}' is not cached locally and auto-pull is disabled."

        try:
            pull_proc = subprocess.run(  # noqa: S603
                [docker_bin, "pull", image],
                capture_output=True,
                text=True,
                timeout=max(10, pull_timeout_seconds),
                check=False,
            )
            if pull_proc.returncode == 0:
                return True, f"Pulled image '{image}'."
            err = pull_proc.stderr.strip() or pull_proc.stdout.strip() or "unknown pull error"
            return False, f"Failed to pull sandbox image '{image}': {err}"
        except subprocess.TimeoutExpired:
            return (
                False,
                f"Pulling sandbox image '{image}' timed out after {pull_timeout_seconds}s.",
            )
        except Exception as exc:
            return False, f"Error pulling sandbox image '{image}': {type(exc).__name__}: {exc}"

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

        lang_key = request.language.strip().lower()
        adapter = LANGUAGE_ADAPTERS.get(lang_key)
        if not adapter:
            return ExecutionResult(
                project_id=request.project_id,
                executed=False,
                status=EvidenceStatus.NOT_IMPLEMENTED,
                sandbox_backend="docker",
                error_message=(
                    f"Unsupported sandbox language '{request.language}'. "
                    f"Supported: {', '.join(sorted(LANGUAGE_ADAPTERS))}."
                ),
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
                script_file = mount_dir / adapter.default_filename
                script_file.write_text(request.code, encoding="utf-8")
                container_target = f"/workspace/{adapter.default_filename}"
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
            image = adapter.image_override or settings.sandbox_docker_image
            img_ok, img_msg = self.ensure_image(
                docker_bin,
                image,
                pull_timeout_seconds=settings.sandbox_image_pull_timeout_seconds,
                auto_pull=settings.sandbox_auto_pull_missing_images,
            )
            if not img_ok:
                return ExecutionResult(
                    project_id=request.project_id,
                    executed=False,
                    status=EvidenceStatus.BLOCKED,
                    sandbox_backend="docker",
                    error_message=img_msg,
                )

            container_name = f"codelens_sbx_{uuid.uuid4().hex[:12]}"
            cmd = [
                docker_bin,
                "run",
                "--rm",
                "--name",
                container_name,
                "--read-only",
                "--cap-drop=ALL",
                "--security-opt=no-new-privileges",
                f"--memory={settings.sandbox_memory_limit}",
                f"--cpus={settings.sandbox_cpu_limit}",
                "--pids-limit=64",
            ]
            if adapter.needs_tmpfs:
                tmpfs_opts = (
                    "/tmp:rw,exec,nosuid,nodev,size=64m"  # noqa: S108
                    if adapter.tmpfs_exec
                    else "/tmp:rw,noexec,nosuid,size=64m"  # noqa: S108
                )
                cmd.extend(["--tmpfs", tmpfs_opts])
            if request.network_disabled and settings.sandbox_network_disabled:
                cmd.append("--network=none")

            exec_args = [part.format(target=container_target) for part in adapter.build_cmd]
            cmd.extend(["-v", f"{host_mount}:/workspace:ro", "-w", "/workspace", image, *exec_args])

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
                subprocess.run(  # noqa: S603
                    [docker_bin, "rm", "-f", container_name],
                    capture_output=True,
                    timeout=5,
                    check=False,
                )
                elapsed = round(time.perf_counter() - start, 4)
                return ExecutionResult(
                    project_id=request.project_id,
                    executed=True,
                    status=EvidenceStatus.BLOCKED,
                    execution_time_seconds=elapsed,
                    sandbox_backend="docker",
                    error_message=f"Execution timed out after {timeout}s.",
                )
