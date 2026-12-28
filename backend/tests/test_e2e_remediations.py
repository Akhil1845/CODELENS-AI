"""Regression tests for E2E remediation tasks (Celery, Docker sandbox, GitHub URL, Generator)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from backend.app.jobs.celery_app import celery_app
from backend.app.schemas.api import GitHubInspectRequest
from code_engine.generator.project_builder import build_and_verify_project
from code_engine.sandbox.docker_runner import LANGUAGE_ADAPTERS, DockerSandboxRunner


def test_celery_app_registers_background_tasks() -> None:
    assert "backend.app.jobs.tasks" in (celery_app.conf.include or [])
    celery_app.loader.import_default_modules()
    assert "codelens.jobs.index_project" in celery_app.tasks
    assert "codelens.jobs.run_workflow" in celery_app.tasks


def test_github_inspect_request_strict_url_validation() -> None:
    valid = GitHubInspectRequest(
        project_id="proj_123",
        repo_url="https://github.com/octocat/Hello-World.git",
    )
    assert valid.repo_url == "https://github.com/octocat/Hello-World"

    invalid_urls = [
        "",
        "not-a-valid-url",
        "http://github.com/octocat/Hello-World",
        "ftp://github.com/octocat/Hello-World",
        "https://evil.com/octocat/Hello-World",
        "https://github.com/octocat",
        "https://user:pass@github.com/octocat/Hello-World",
        "https://github.com/octocat/Hello-World?tab=readme",
        "https://github.com/octocat/Hello-World#top",
    ]
    for bad in invalid_urls:
        with pytest.raises(ValidationError):
            GitHubInspectRequest(project_id="proj_123", repo_url=bad)


def test_docker_sandbox_c_cpp_adapters_allow_tmpfs_exec() -> None:
    assert LANGUAGE_ADAPTERS["c"].needs_tmpfs is True
    assert LANGUAGE_ADAPTERS["c"].tmpfs_exec is True
    assert LANGUAGE_ADAPTERS["cpp"].tmpfs_exec is True


def test_docker_sandbox_ensure_image_reports_missing_when_autopull_disabled(monkeypatch) -> None:
    runner = DockerSandboxRunner()

    class _Proc:
        returncode = 1
        stdout = ""
        stderr = "No such image"

    monkeypatch.setattr("code_engine.sandbox.docker_runner.subprocess.run", lambda *a, **kw: _Proc())
    ok, msg = runner.ensure_image("docker", "missing:tag", auto_pull=False)
    assert ok is False
    assert "not cached locally" in msg


def test_multi_file_project_generator_produces_complete_project() -> None:
    py_proj = build_and_verify_project(
        project_name="Student Management System",
        description="Manage student records with a database and REST API.",
        stack="python-fastapi",
        verify_in_sandbox=False,
    )
    paths = {f.path for f in py_proj.files}
    assert {"app/main.py", "app/store.py", "tests/test_app.py", "requirements.txt", ".env.example", "Dockerfile", "docker-compose.yml", "README.md"}.issubset(paths)
    assert py_proj.include_database is True

    node_proj = build_and_verify_project(
        project_name="Inventory Node API",
        description="Node express service for inventory",
        stack="node-express",
        verify_in_sandbox=False,
    )
    node_paths = {f.path for f in node_proj.files}
    assert {"src/index.js", "src/store.js", "tests/app.test.js", "package.json", ".env.example", "Dockerfile", "README.md"}.issubset(node_paths)


def test_generated_project_zip_excludes_secrets_and_blocks_traversal() -> None:
    import io
    import zipfile

    from code_engine.generator.project_builder import (
        GeneratedFile,
        build_project_zip_bytes,
    )

    built = build_and_verify_project(
        project_name="Zip Verify App",
        description="FastAPI service",
        stack="python-fastapi",
        verify_in_sandbox=False,
    )
    built.files.append(GeneratedFile(path=".env", language="dotenv", content="SECRET=should_not_ship"))
    archive_bytes = build_project_zip_bytes(built)
    with zipfile.ZipFile(io.BytesIO(archive_bytes), "r") as zf:
        names = set(zf.namelist())
    assert "zip-verify-app/.env.example" in names
    assert "zip-verify-app/.env" not in names
    assert "zip-verify-app/app/main.py" in names

    built.files.append(GeneratedFile(path="../outside.txt", language="text", content="bad"))
    with pytest.raises(ValueError):
        build_project_zip_bytes(built)


def test_security_scanner_status_reports_install_hints() -> None:
    from security_qa.service import get_security_qa_service

    status = get_security_qa_service().get_scanner_status()
    assert "bandit" in status["external_scanners"]
    assert "semgrep" in status["external_scanners"]
    assert "trivy" in status["external_scanners"]
    for info in status["external_scanners"].values():
        assert isinstance(info["installed"], bool)
        assert info["install_hint"]
