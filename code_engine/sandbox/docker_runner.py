"""Isolated Docker sandbox runner enforcing network, CPU, memory, and timeout caps."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from backend.app.core.config import get_settings
from code_engine.traces.collector import extract_trace_payload
from code_engine.traces.gdb_tracer import build_gdb_container_command, parse_gdb_trace_output
from code_engine.traces.jdb_tracer import build_jdb_container_command, parse_jdb_trace_output
from code_engine.traces.node_tracer import build_node_trace_runner
from code_engine.traces.python_tracer import build_container_trace_runner
from shared.enums import EvidenceStatus
from shared.schemas import ExecutionRequest, ExecutionResult
from shared.utilities import safe_resolve_path

_TRACE_LANG_ALIASES: dict[str, str] = {
    "python": "python",
    "py": "python",
    "javascript": "javascript",
    "js": "javascript",
    "node": "javascript",
    "typescript": "typescript",
    "ts": "typescript",
    "java": "java",
    "c": "c",
    "cpp": "cpp",
    "c++": "cpp",
}

_TRACE_LANG_FILENAMES: dict[str, str] = {
    "python": "_sandbox_entry.py",
    "javascript": "_sandbox_entry.js",
    "typescript": "_sandbox_entry.ts",
    "java": "Main.java",
    "c": "_sandbox_entry.c",
    "cpp": "_sandbox_entry.cpp",
}

_TRACE_LANG_IMAGES: dict[str, str] = {
    "javascript": "node:22-alpine",
    "typescript": "node:22-alpine",
    "java": "eclipse-temurin:21-jdk-alpine",
    "c": "gcc:13-bookworm",
    "cpp": "gcc:13-bookworm",
}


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

    def build_docker_command(
        self,
        *,
        docker_bin: str,
        image: str,
        host_mount: str,
        inner_cmd: list[str],
        memory_limit: str,
        cpu_limit: str,
        network_disabled: bool,
        allow_tmp_exec: bool = False,
    ) -> list[str]:
        """Build the hardened `docker run` command with strict resource and network isolation."""
        tmpfs_opts = (
            "/tmp:rw,exec,nosuid,nodev,size=64m"  # noqa: S108
            if allow_tmp_exec
            else "/tmp:rw,noexec,nosuid,nodev,size=32m"  # noqa: S108
        )
        cmd = [
            docker_bin,
            "run",
            "--rm",
            "--read-only",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            f"--memory={memory_limit}",
            f"--cpus={cpu_limit}",
            "--pids-limit=64",
            "--tmpfs",
            tmpfs_opts,
        ]
        if network_disabled:
            cmd.append("--network=none")
        cmd.extend(["-v", f"{host_mount}:/workspace:ro", "-w", "/workspace", image, *inner_cmd])
        return cmd

    def execute_with_trace(
        self,
        request: ExecutionRequest,
        *,
        project_path: Path | None = None,
        capture_trace: bool = True,
        max_steps: int = 500,
    ) -> dict[str, Any]:
        """Execute code in Docker and return ExecutionResult plus real trace metadata."""
        settings = get_settings()
        if not settings.sandbox_enabled:
            res = ExecutionResult(
                project_id=request.project_id,
                executed=False,
                status=EvidenceStatus.BLOCKED,
                sandbox_backend="docker",
                error_message="Sandbox execution is disabled by configuration.",
            )
            return {
                "result": res,
                "trace_steps": [],
                "trace_status": EvidenceStatus.BLOCKED.value,
                "trace_backend": None,
            }

        lang = _TRACE_LANG_ALIASES.get(request.language.lower())
        if not lang:
            res = ExecutionResult(
                project_id=request.project_id,
                executed=False,
                status=EvidenceStatus.NOT_IMPLEMENTED,
                sandbox_backend="docker",
                error_message=f"Unsupported sandbox language: '{request.language}'.",
            )
            return {
                "result": res,
                "trace_steps": [],
                "trace_status": EvidenceStatus.NOT_IMPLEMENTED.value,
                "trace_backend": None,
            }

        docker_ok, docker_msg = self.is_docker_available()
        if not docker_ok:
            res = ExecutionResult(
                project_id=request.project_id,
                executed=False,
                status=EvidenceStatus.BLOCKED,
                sandbox_backend="docker",
                error_message=f"Refusing host execution because Docker sandbox is unavailable: {docker_msg}",
            )
            return {
                "result": res,
                "trace_steps": [],
                "trace_status": EvidenceStatus.BLOCKED.value,
                "trace_backend": None,
            }

        timeout = min(request.timeout_seconds, settings.sandbox_timeout_seconds)
        start = time.perf_counter()

        with tempfile.TemporaryDirectory(prefix="codelens_sbx_") as tmpdir:
            mount_dir = Path(tmpdir)
            if request.code is not None:
                entry_name = _TRACE_LANG_FILENAMES[lang]
                script_file = mount_dir / entry_name
                script_file.write_text(request.code, encoding="utf-8")
                container_target = f"/workspace/{entry_name}"
                host_mount = str(mount_dir)
            elif request.entrypoint and project_path:
                safe_entry = safe_resolve_path(project_path, request.entrypoint)
                if not safe_entry.exists():
                    res = ExecutionResult(
                        project_id=request.project_id,
                        executed=False,
                        status=EvidenceStatus.NOT_DETECTED,
                        sandbox_backend="docker",
                        error_message=f"Entrypoint not found: {request.entrypoint}",
                    )
                    return {
                        "result": res,
                        "trace_steps": [],
                        "trace_status": EvidenceStatus.NOT_DETECTED.value,
                        "trace_backend": None,
                    }
                rel_entry = safe_entry.relative_to(Path(project_path).resolve()).as_posix()
                container_target = f"/workspace/{rel_entry}"
                host_mount = str(Path(project_path).resolve())
            else:
                res = ExecutionResult(
                    project_id=request.project_id,
                    executed=False,
                    status=EvidenceStatus.BLOCKED,
                    sandbox_backend="docker",
                    error_message="Provide either inline 'code' or a valid 'entrypoint' within project_path.",
                )
                return {
                    "result": res,
                    "trace_steps": [],
                    "trace_status": EvidenceStatus.BLOCKED.value,
                    "trace_backend": None,
                }

            image = (
                settings.sandbox_docker_image if lang == "python" else _TRACE_LANG_IMAGES[lang]
            )
            allow_tmp_exec = lang in {"java", "c", "cpp", "typescript"}
            trace_backend: str | None = None

            if lang == "python":
                if capture_trace:
                    tracer_src = build_container_trace_runner(
                        container_target, max_steps=max_steps
                    )
                    inner_cmd = ["python", "-c", tracer_src]
                    trace_backend = "sys.settrace"
                else:
                    inner_cmd = ["python", container_target]
            elif lang == "javascript":
                if capture_trace:
                    tracer_src = build_node_trace_runner(
                        container_target, max_steps=max_steps
                    )
                    inner_cmd = ["node", "-e", tracer_src]
                    trace_backend = "node:inspector"
                else:
                    inner_cmd = ["node", container_target]
            elif lang == "typescript":
                if capture_trace:
                    tracer_src = build_node_trace_runner(
                        container_target, is_typescript=True, max_steps=max_steps
                    )
                    inner_cmd = ["node", "-e", tracer_src]
                    trace_backend = "node:inspector"
                else:
                    inner_cmd = [
                        "sh",
                        "-c",
                        f"node --experimental-strip-types {container_target}",
                    ]
            elif lang == "java":
                if capture_trace:
                    inner_cmd = [
                        "sh",
                        "-c",
                        build_jdb_container_command(container_target, max_steps=max_steps),
                    ]
                    trace_backend = "jdb"
                else:
                    inner_cmd = [
                        "sh",
                        "-c",
                        f"mkdir -p /tmp/build && cp {container_target} /tmp/build/Main.java "
                        "&& javac -g -d /tmp/build /tmp/build/Main.java && java -cp /tmp/build Main",
                    ]
            elif lang in {"c", "cpp"}:
                if capture_trace:
                    inner_cmd = [
                        "sh",
                        "-c",
                        build_gdb_container_command(
                            container_target, is_cpp=(lang == "cpp"), max_steps=max_steps
                        ),
                    ]
                    trace_backend = "gdb"
                elif lang == "c":
                    inner_cmd = [
                        "sh",
                        "-c",
                        f"gcc -g -O0 {container_target} -o /tmp/a.out && /tmp/a.out",
                    ]
                else:
                    inner_cmd = [
                        "sh",
                        "-c",
                        f"g++ -g -O0 -std=c++17 {container_target} -o /tmp/a.out && /tmp/a.out",
                    ]

            docker_bin = shutil.which("docker") or "docker"
            cmd = self.build_docker_command(
                docker_bin=docker_bin,
                image=image,
                host_mount=host_mount,
                inner_cmd=inner_cmd,
                memory_limit=settings.sandbox_memory_limit,
                cpu_limit=settings.sandbox_cpu_limit,
                network_disabled=bool(
                    request.network_disabled and settings.sandbox_network_disabled
                ),
                allow_tmp_exec=allow_tmp_exec,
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
                raw_stdout = proc.stdout or ""
                if trace_backend == "gdb":
                    user_stdout, trace_steps = parse_gdb_trace_output(
                        raw_stdout, Path(container_target).name
                    )
                elif trace_backend == "jdb":
                    user_stdout, trace_steps = parse_jdb_trace_output(raw_stdout)
                else:
                    user_stdout, trace_steps, _ = extract_trace_payload(raw_stdout)
                trace_status = (
                    EvidenceStatus.RUNTIME_VERIFIED.value
                    if trace_steps
                    else (
                        EvidenceStatus.NOT_IMPLEMENTED.value
                        if capture_trace and trace_backend is None
                        else EvidenceStatus.NOT_DETECTED.value
                    )
                )
                res = ExecutionResult(
                    project_id=request.project_id,
                    executed=True,
                    status=EvidenceStatus.RUNTIME_VERIFIED,
                    exit_code=proc.returncode,
                    stdout=user_stdout[:16000],
                    stderr=(proc.stderr or "")[:16000],
                    execution_time_seconds=elapsed,
                    sandbox_backend="docker",
                )
                return {
                    "result": res,
                    "trace_steps": trace_steps,
                    "trace_status": trace_status,
                    "trace_backend": trace_backend,
                }
            except subprocess.TimeoutExpired:
                elapsed = round(time.perf_counter() - start, 4)
                res = ExecutionResult(
                    project_id=request.project_id,
                    executed=True,
                    status=EvidenceStatus.BLOCKED,
                    execution_time_seconds=elapsed,
                    sandbox_backend="docker",
                    error_message=f"Execution timed out after {timeout}s.",
                )
                return {
                    "result": res,
                    "trace_steps": [],
                    "trace_status": EvidenceStatus.BLOCKED.value,
                    "trace_backend": trace_backend,
                }
