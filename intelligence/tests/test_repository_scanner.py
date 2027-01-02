"""Focused unit tests for the Project Intelligence repository scanner."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from intelligence.repository import (
    RepositoryScanResult,
    ScannedFile,
    scan_repository,
    scan_repository_files,
)
from intelligence.repository import scanner as scanner_module
from intelligence.service import IntelligenceService
from shared.constants import DEFAULT_MAX_INDEX_FILE_BYTES
from shared.exceptions import PathTraversalError


def test_recursive_discovery_nested_dirs_and_relative_paths(tmp_path: Path) -> None:
    (tmp_path / "src" / "api" / "v1").mkdir(parents=True)
    (tmp_path / "docs").mkdir()
    (tmp_path / "src" / "main.py").write_text("print('hi')\n", encoding="utf-8")
    (tmp_path / "src" / "api" / "v1" / "routes.ts").write_text(
        "export const ping = () => 'ok';\n", encoding="utf-8"
    )
    (tmp_path / "docs" / "README.md").write_text("# Demo\n", encoding="utf-8")

    result = scan_repository(tmp_path)
    assert isinstance(result, RepositoryScanResult)
    assert result.root_dir == tmp_path.resolve()
    rel_paths = [f.relative_path for f in result.files]
    assert rel_paths == ["docs/README.md", "src/api/v1/routes.ts", "src/main.py"]
    assert all("\\" not in p for p in rel_paths)
    assert result.discovered_directories == ["docs", "src", "src/api", "src/api/v1"]
    assert result.scanned_file_count == 3
    assert result.skipped_file_count == 0
    assert result.total_discovered_files == 3
    assert result.extension_counts == {".md": 1, ".py": 1, ".ts": 1}
    assert result.errors == []

    # Backward-compatible facade returns identical ScannedFile list
    compat = scan_repository_files(tmp_path)
    assert [f.relative_path for f in compat] == rel_paths


def test_ignored_directories_root_nested_and_ancestor_safety(tmp_path: Path) -> None:
    # Create workspace nested inside an ancestor directory whose name is in IGNORED_DIRECTORIES.
    project_root = tmp_path / "build" / "env" / "my_project"
    (project_root / ".git").mkdir(parents=True)
    (project_root / "node_modules" / "pkg").mkdir(parents=True)
    (project_root / ".venv" / "lib").mkdir(parents=True)
    (project_root / "backend" / ".venv" / "lib").mkdir(parents=True)
    (project_root / "frontend" / "dist").mkdir(parents=True)
    (project_root / "backend" / "__pycache__").mkdir(parents=True)
    (project_root / ".idea").mkdir(parents=True)
    (project_root / ".vscode").mkdir(parents=True)
    (project_root / "vendor" / "dep").mkdir(parents=True)
    (project_root / "app" / "coverage").mkdir(parents=True)
    (project_root / "web" / ".nuxt").mkdir(parents=True)

    (project_root / "app.py").write_text("x = 1\n", encoding="utf-8")
    (project_root / "backend" / "service.py").write_text("y = 2\n", encoding="utf-8")
    (project_root / ".git" / "config").write_text("[core]\n", encoding="utf-8")
    (project_root / "node_modules" / "pkg" / "index.js").write_text("export {}\n", encoding="utf-8")
    (project_root / ".venv" / "lib" / "site.py").write_text("z = 3\n", encoding="utf-8")
    (project_root / "backend" / ".venv" / "lib" / "mod.py").write_text("w = 4\n", encoding="utf-8")
    (project_root / "frontend" / "dist" / "bundle.js").write_text("/* built */\n", encoding="utf-8")
    (project_root / "backend" / "__pycache__" / "service.cpython-312.pyc").write_bytes(b"\x00\x01")
    (project_root / ".idea" / "workspace.xml").write_text("<project/>\n", encoding="utf-8")
    (project_root / ".vscode" / "settings.json").write_text("{}\n", encoding="utf-8")
    (project_root / "vendor" / "dep" / "lib.php").write_text("<?php\n", encoding="utf-8")
    (project_root / "app" / "coverage" / "lcov.info").write_text("TN:\n", encoding="utf-8")
    (project_root / "web" / ".nuxt" / "app.js").write_text("// nuxt\n", encoding="utf-8")

    result = scan_repository(project_root)
    rel_paths = [f.relative_path for f in result.files]
    assert rel_paths == ["app.py", "backend/service.py"]
    assert set(result.ignored_directories) == {
        ".git",
        ".idea",
        ".venv",
        ".vscode",
        "app/coverage",
        "backend/.venv",
        "backend/__pycache__",
        "frontend/dist",
        "node_modules",
        "vendor",
        "web/.nuxt",
    }


def test_extension_recognition_and_special_files(tmp_path: Path) -> None:
    expected_ext_files = {
        "main.py": ("python", "code"),
        "App.java": ("java", "code"),
        "index.js": ("javascript", "code"),
        "View.jsx": ("javascript", "code"),
        "util.ts": ("typescript", "code"),
        "Card.tsx": ("typescript", "code"),
        "core.c": ("c", "code"),
        "engine.cpp": ("cpp", "code"),
        "core.h": ("c_header", "code"),
        "engine.hpp": ("cpp_header", "code"),
        "Program.cs": ("csharp", "code"),
        "main.go": ("go", "code"),
        "index.php": ("php", "code"),
        "app.rb": ("ruby", "code"),
        "Main.kt": ("kotlin", "code"),
        "App.swift": ("swift", "code"),
        "lib.rs": ("rust", "code"),
        "index.html": ("html", "code"),
        "site.css": ("css", "code"),
        "theme.scss": ("scss", "code"),
        "schema.sql": ("sql", "code"),
        "Page.vue": ("vue", "code"),
        "Widget.svelte": ("svelte", "code"),
        "data.json": ("json", "config"),
        "config.yaml": ("yaml", "config"),
        "config.yml": ("yaml", "config"),
        "settings.toml": ("toml", "config"),
        "pom.custom.xml": ("xml", "config"),
        "README.md": ("markdown", "documentation"),
        "run.sh": ("shell", "code"),
        "run.ps1": ("powershell", "code"),
        "main.tf": ("terraform", "infrastructure"),
    }
    special_files = {
        "Dockerfile": ("dockerfile", "infrastructure"),
        "Dockerfile.backend": ("dockerfile", "infrastructure"),
        "Dockerfile.frontend": ("dockerfile", "infrastructure"),
        "Containerfile": ("containerfile", "infrastructure"),
        "Makefile": ("makefile", "infrastructure"),
        "Jenkinsfile": ("jenkinsfile", "infrastructure"),
        "Procfile": ("procfile", "infrastructure"),
        ".gitignore": ("gitignore", "config"),
        ".dockerignore": ("dockerignore", "config"),
        "requirements.txt": ("requirements", "manifest"),
        "requirements-dev.txt": ("requirements", "manifest"),
        "package.json": ("json", "manifest"),
        "pyproject.toml": ("toml", "manifest"),
        "pom.xml": ("xml", "manifest"),
        "build.gradle": ("gradle", "manifest"),
        "go.mod": ("go_mod", "manifest"),
        "Cargo.toml": ("toml", "manifest"),
    }

    for name in expected_ext_files:
        (tmp_path / name).write_text("content\n", encoding="utf-8")
    for name in special_files:
        (tmp_path / name).write_text("content\n", encoding="utf-8")

    # Custom extensible extension support
    (tmp_path / "queries.graphql").write_text("type Query { ok: Boolean }\n", encoding="utf-8")

    result = scan_repository(
        tmp_path,
        extra_extensions={".graphql": ("graphql", "code")},
    )
    by_path = {f.relative_path: f for f in result.files}

    for name, (lang, category) in expected_ext_files.items():
        assert name in by_path, f"Missing extension file: {name}"
        assert by_path[name].language == lang
        assert by_path[name].category == category

    for name, (lang, category) in special_files.items():
        assert name in by_path, f"Missing special file: {name}"
        assert by_path[name].language == lang
        assert by_path[name].category == category
        assert by_path[name].is_special_file is True

    assert "queries.graphql" in by_path
    assert by_path["queries.graphql"].language == "graphql"


def test_intelligence_service_detects_dockerfile_backend_via_scanner(tmp_path: Path) -> None:
    (tmp_path / "infrastructure" / "docker").mkdir(parents=True)
    (tmp_path / "infrastructure" / "docker" / "Dockerfile.backend").write_text(
        "FROM python:3.12-slim\n", encoding="utf-8"
    )
    report = IntelligenceService().analyze_project("proj_docker_01", tmp_path)
    assert any(item.name == "Docker Image" for item in report.infrastructure)


def test_binary_files_and_invalid_utf8_are_skipped(tmp_path: Path) -> None:
    (tmp_path / "ok.py").write_text("ok = True\n", encoding="utf-8")
    (tmp_path / "nul_payload.py").write_bytes(b"print('a')\x00\x01\x02")
    (tmp_path / "control_heavy.txt").write_bytes(bytes([1, 2, 3, 4, 5, 6] * 20))
    (tmp_path / "bad_utf8.md").write_bytes(b"# title\n\xff\xfe\xfd\n")
    (tmp_path / "image.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")

    result = scan_repository(tmp_path)
    assert [f.relative_path for f in result.files] == ["ok.py"]
    reasons = {rec.relative_path: rec.reason for rec in result.skipped_files}
    assert reasons["nul_payload.py"] == "binary_file"
    assert reasons["control_heavy.txt"] == "binary_file"
    assert reasons["bad_utf8.md"] == "decode_error"
    assert reasons["image.png"] == "unsupported_file"
    assert result.errors == []


def test_oversized_files_and_default_limit_without_backend_coupling(
    tmp_path: Path,
) -> None:
    (tmp_path / "small.py").write_text("a = 1\n", encoding="utf-8")
    (tmp_path / "large.py").write_text("x = '" + ("a" * 200) + "'\n", encoding="utf-8")

    # Explicit max_bytes override (how backend callers supply MAX_INDEX_FILE_SIZE_KB)
    res_explicit = scan_repository(tmp_path, max_bytes=64)
    assert [f.relative_path for f in res_explicit.files] == ["small.py"]
    assert res_explicit.skipped_files[0].relative_path == "large.py"
    assert res_explicit.skipped_files[0].reason == "oversized_file"
    assert res_explicit.skipped_files[0].size_bytes is not None
    assert res_explicit.skipped_files[0].size_bytes > 64

    # Default max_bytes=None uses shared DEFAULT_MAX_INDEX_FILE_BYTES (no backend import)
    oversized_default = tmp_path / "over_default.py"
    oversized_default.write_text("#" * (DEFAULT_MAX_INDEX_FILE_BYTES + 10), encoding="utf-8")
    res_default = scan_repository(tmp_path)
    skipped_default = {r.relative_path: r for r in res_default.skipped_files}
    assert skipped_default["over_default.py"].reason == "oversized_file"

    scanner_source = Path(scanner_module.__file__).read_text(encoding="utf-8")
    assert "from backend." not in scanner_source
    assert "import backend" not in scanner_source

    with pytest.raises(ValueError, match="non-negative"):
        scan_repository(tmp_path, max_bytes=-1)


def test_coverage_source_package_scanned_while_generated_coverage_ignored(
    tmp_path: Path,
) -> None:
    # Legitimate Python source package named coverage (mirrors security_qa/coverage/).
    src_cov = tmp_path / "security_qa" / "coverage"
    src_cov.mkdir(parents=True)
    (src_cov / "__init__.py").write_text('"""Coverage analyzer package."""\n', encoding="utf-8")
    (src_cov / "reporter.py").write_text("def summarize(): return {}\n", encoding="utf-8")

    # Python package containing __init__.py stays scanned even if a marker file sits beside it.
    pkg_with_marker = tmp_path / "analytics" / "coverage"
    pkg_with_marker.mkdir(parents=True)
    (pkg_with_marker / "__init__.py").write_text("", encoding="utf-8")
    (pkg_with_marker / "status.json").write_text("{}\n", encoding="utf-8")

    # Generated coverage output directories must be ignored under default rules.
    gen_lcov = tmp_path / "web" / "coverage"
    gen_lcov.mkdir(parents=True)
    (gen_lcov / "lcov.info").write_text("TN:\nend_of_record\n", encoding="utf-8")
    (gen_lcov / "helper.js").write_text("export {}\n", encoding="utf-8")

    gen_report = tmp_path / "frontend" / "coverage" / "lcov-report"
    gen_report.mkdir(parents=True)
    (gen_report / "index.html").write_text("<html></html>\n", encoding="utf-8")

    gen_py_xml = tmp_path / "services" / "coverage"
    gen_py_xml.mkdir(parents=True)
    (gen_py_xml / "coverage.xml").write_text("<coverage/>\n", encoding="utf-8")

    gen_html_assets = tmp_path / "ui" / "coverage"
    gen_html_assets.mkdir(parents=True)
    (gen_html_assets / "index.html").write_text("<html></html>\n", encoding="utf-8")
    (gen_html_assets / "prettify.js").write_text("/* generated */\n", encoding="utf-8")

    htmlcov_dir = tmp_path / "htmlcov"
    htmlcov_dir.mkdir()
    (htmlcov_dir / "index.html").write_text("<html></html>\n", encoding="utf-8")

    result = scan_repository(tmp_path)
    rel_paths = [f.relative_path for f in result.files]
    assert "security_qa/coverage/__init__.py" in rel_paths
    assert "security_qa/coverage/reporter.py" in rel_paths
    assert "analytics/coverage/__init__.py" in rel_paths
    assert "web/coverage/helper.js" not in rel_paths
    assert "frontend/coverage/lcov-report/index.html" not in rel_paths
    assert "services/coverage/coverage.xml" not in rel_paths
    assert "ui/coverage/index.html" not in rel_paths
    assert "htmlcov/index.html" not in rel_paths
    assert {
        "frontend/coverage",
        "htmlcov",
        "services/coverage",
        "ui/coverage",
        "web/coverage",
    }.issubset(set(result.ignored_directories))

    # Explicit ignored_dirs override is still honored unconditionally.
    explicit = scan_repository(tmp_path, ignored_dirs={"coverage"})
    assert "security_qa/coverage/__init__.py" not in [f.relative_path for f in explicit.files]
    assert "security_qa/coverage" in explicit.ignored_directories


def test_hardcoded_secret_in_source_does_not_leak_in_scanner_metadata(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    expected_source_value = "sk-HARDCODEDTESTSECRET9876543210ABC"
    bad_utf8 = tmp_path / "bad_secret.py"
    bad_utf8.write_bytes(f"API_KEY='{expected_source_value}'\n\xff\xfe".encode("latin-1"))
    locked = tmp_path / "locked_secret.py"
    locked.write_text(f"API_KEY='{expected_source_value}'\n", encoding="utf-8")

    real_open = Path.open

    def _mock_open(self: Path, *args, **kwargs):
        if self.resolve() == locked.resolve():
            raise PermissionError(f"denied while holding {expected_source_value}")
        return real_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", _mock_open)

    result = scan_repository(tmp_path)
    skipped_by_path = {r.relative_path: r for r in result.skipped_files}
    assert skipped_by_path["bad_secret.py"].reason == "decode_error"
    assert skipped_by_path["bad_secret.py"].status == "skipped"
    assert skipped_by_path["locked_secret.py"].reason == "read_error"
    assert skipped_by_path["locked_secret.py"].status == "error"
    assert len(result.errors) == 1

    combined_metadata = " ".join(
        [
            *result.warnings,
            *result.errors,
            *(f"{r.relative_path} {r.reason} {r.detail}" for r in result.skipped_files),
            *result.extension_counts.keys(),
        ]
    )
    assert expected_source_value not in combined_metadata


def test_unreadable_file_does_not_crash_scan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "good.py").write_text("ok = 1\n", encoding="utf-8")
    blocked = tmp_path / "locked.py"
    blocked.write_text("secret_or_unreadable = 1\n", encoding="utf-8")

    real_open = Path.open

    def _mock_open(self: Path, *args, **kwargs):
        if self.resolve() == blocked.resolve():
            raise PermissionError("Access denied in test")
        return real_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", _mock_open)

    result = scan_repository(tmp_path)
    assert [f.relative_path for f in result.files] == ["good.py"]
    assert len(result.skipped_files) == 1
    assert result.skipped_files[0].relative_path == "locked.py"
    assert result.skipped_files[0].status == "error"
    assert result.skipped_files[0].reason == "read_error"
    assert len(result.errors) == 1


def test_sensitive_files_are_never_read_or_exposed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sentinel = "SUPER_SECRET_DO_NOT_READ_VALUE_987654"
    sensitive_names = [
        ".env",
        ".env.local",
        ".env.production",
        ".envrc",
        "prod.env",
        "server.pem",
        "private.key",
        "id_rsa",
        "id_ed25519_deploy",
        "credentials",
        "aws_credentials",
        "secrets",
        "credentials.json",
        "credentials.toml",
        "secrets.yaml",
        "secrets.toml",
        "app_secret.toml",
        "database_credentials.toml",
        "terraform.tfvars",
        "google_client_secret.json",
    ]
    ordinary_files = [
        "secrets_helper.py",
        "pyproject.toml",
        "Cargo.toml",
        "settings.toml",
    ]
    for name in sensitive_names:
        (tmp_path / name).write_text(f"TOKEN={sentinel}\n", encoding="utf-8")
    (tmp_path / "secrets_helper.py").write_text("def mask(v): return '***'\n", encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text("[project]\nname = 'demo'\n", encoding="utf-8")
    (tmp_path / "Cargo.toml").write_text("[package]\nname = 'demo'\n", encoding="utf-8")
    (tmp_path / "settings.toml").write_text("[app]\ndebug = false\n", encoding="utf-8")

    real_open = Path.open

    def _forbid_sensitive_open(self: Path, *args, **kwargs):
        if self.name in sensitive_names:
            raise AssertionError(f"Scanner attempted to open sensitive file: {self.name}")
        return real_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", _forbid_sensitive_open)

    result = scan_repository(tmp_path)
    assert sorted(f.relative_path for f in result.files) == sorted(ordinary_files)
    skipped_map = {rec.relative_path: rec for rec in result.skipped_files}
    for name in sensitive_names:
        assert skipped_map[name].reason == "sensitive_file"
        assert skipped_map[name].category == "sensitive"
        assert sentinel not in skipped_map[name].detail
    assert all(sentinel not in w for w in result.warnings)
    assert all(sentinel not in e for e in result.errors)


def test_symlinks_are_not_followed(tmp_path: Path) -> None:
    project = tmp_path / "project"
    outside = tmp_path / "outside"
    project.mkdir()
    outside.mkdir()
    (project / "app.py").write_text("print('safe')\n", encoding="utf-8")
    outside_file = outside / "outside.py"
    outside_file.write_text("print('outside')\n", encoding="utf-8")

    file_link = project / "link_outside.py"
    dir_link = project / "link_dir"
    created_any = False
    try:
        os.symlink(outside_file, file_link)
        created_any = True
    except (OSError, NotImplementedError):
        pass
    try:
        os.symlink(outside, dir_link, target_is_directory=True)
        created_any = True
    except (OSError, NotImplementedError):
        pass

    if not created_any:
        pytest.skip("OS does not permit creating symlinks in this environment.")

    result = scan_repository(project)
    assert [f.relative_path for f in result.files] == ["app.py"]
    if file_link.exists() or file_link.is_symlink():
        assert any(
            rec.relative_path == "link_outside.py" and rec.reason == "symlink"
            for rec in result.skipped_files
        )
    if dir_link.exists() or dir_link.is_symlink():
        assert any("link_dir" in w for w in result.warnings)


def test_symlink_detection_via_mock_when_os_restricts_symlinks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "safe.py").write_text("ok = True\n", encoding="utf-8")
    fake_file_link = tmp_path / "fake_link.py"
    fake_file_link.write_text("should_skip = True\n", encoding="utf-8")
    fake_dir_link = tmp_path / "fake_dir"
    fake_dir_link.mkdir()
    (fake_dir_link / "nested.py").write_text("should_not_visit = True\n", encoding="utf-8")

    real_is_symlink = Path.is_symlink

    def _mock_is_symlink(self: Path) -> bool:
        if self.name in {"fake_link.py", "fake_dir"}:
            return True
        return real_is_symlink(self)

    monkeypatch.setattr(Path, "is_symlink", _mock_is_symlink)

    result = scan_repository(tmp_path)
    assert [f.relative_path for f in result.files] == ["safe.py"]
    assert any(
        rec.relative_path == "fake_link.py" and rec.reason == "symlink"
        for rec in result.skipped_files
    )
    assert any("fake_dir" in w for w in result.warnings)


def test_path_escape_outside_root_is_blocked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "inside.py").write_text("ok = True\n", encoding="utf-8")
    escaping = tmp_path / "escape.py"
    escaping.write_text("should_not_read = True\n", encoding="utf-8")

    real_safe_resolve = scanner_module.safe_resolve_path

    def _mock_safe_resolve(base_dir: Path | str, target: Path | str) -> Path:
        if Path(target).name == "escape.py":
            raise PathTraversalError("Simulated path escape outside root.")
        return real_safe_resolve(base_dir, target)

    monkeypatch.setattr(scanner_module, "safe_resolve_path", _mock_safe_resolve)

    result = scan_repository(tmp_path)
    assert [f.relative_path for f in result.files] == ["inside.py"]
    assert any(
        rec.relative_path == "escape.py" and rec.reason == "path_escape"
        for rec in result.skipped_files
    )
    assert any("escape.py" in w for w in result.warnings)


def test_path_resolution_oserror_and_runtime_error_are_handled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    valid_dir = tmp_path / "valid_pkg"
    bad_os_dir = tmp_path / "bad_os_dir"
    bad_rt_dir = tmp_path / "bad_rt_dir"
    valid_dir.mkdir()
    bad_os_dir.mkdir()
    bad_rt_dir.mkdir()

    (valid_dir / "ok.py").write_text("ok = True\n", encoding="utf-8")
    (bad_os_dir / "hidden.py").write_text("skip = True\n", encoding="utf-8")
    (bad_rt_dir / "loop.py").write_text("skip = True\n", encoding="utf-8")
    (tmp_path / "good.py").write_text("good = True\n", encoding="utf-8")
    (tmp_path / "bad_os_file.py").write_text("skip = True\n", encoding="utf-8")
    (tmp_path / "bad_rt_file.py").write_text("skip = True\n", encoding="utf-8")

    real_safe_resolve = scanner_module.safe_resolve_path
    sensitive_detail = "INTERNAL_RESOLVE_DETAIL_NEVER_LEAK"

    def _mock_safe_resolve(base_dir: Path | str, target: Path | str) -> Path:
        name = Path(target).name
        if name in {"bad_os_dir", "bad_os_file.py"}:
            raise OSError(f"stat failed with {sensitive_detail}")
        if name in {"bad_rt_dir", "bad_rt_file.py"}:
            raise RuntimeError(f"symlink loop with {sensitive_detail}")
        return real_safe_resolve(base_dir, target)

    monkeypatch.setattr(scanner_module, "safe_resolve_path", _mock_safe_resolve)

    result = scan_repository(tmp_path)
    assert [f.relative_path for f in result.files] == ["good.py", "valid_pkg/ok.py"]
    skipped_map = {r.relative_path: r for r in result.skipped_files}
    assert skipped_map["bad_os_file.py"].status == "error"
    assert skipped_map["bad_os_file.py"].reason == "resolve_error"
    assert skipped_map["bad_rt_file.py"].status == "error"
    assert skipped_map["bad_rt_file.py"].reason == "resolve_error"
    assert any("bad_os_dir" in e and "OSError" in e for e in result.errors)
    assert any("bad_rt_dir" in e and "RuntimeError" in e for e in result.errors)
    combined = " ".join(
        [
            *result.warnings,
            *result.errors,
            *(r.detail for r in result.skipped_files),
        ]
    )
    assert sensitive_detail not in combined


def test_empty_and_missing_directories(tmp_path: Path) -> None:
    empty_dir = tmp_path / "empty_repo"
    empty_dir.mkdir()
    empty_res = scan_repository(empty_dir)
    assert empty_res.files == []
    assert empty_res.skipped_files == []
    assert empty_res.total_discovered_files == 0
    assert empty_res.errors == []

    missing_res = scan_repository(tmp_path / "does_not_exist")
    assert missing_res.files == []
    assert len(missing_res.warnings) == 1
    assert scan_repository_files(tmp_path / "does_not_exist") == []

    single_file = tmp_path / "not_a_dir.py"
    single_file.write_text("x = 1\n", encoding="utf-8")
    file_res = scan_repository(single_file)
    assert file_res.files == []
    assert len(file_res.warnings) == 1


def test_large_number_of_files_and_ignored_tree(tmp_path: Path) -> None:
    for group in range(10):
        sub = tmp_path / f"pkg_{group}"
        sub.mkdir()
        for idx in range(50):
            (sub / f"mod_{idx}.py").write_text(f"VAL = {group * 100 + idx}\n", encoding="utf-8")

    ignored_nm = tmp_path / "node_modules" / "huge_dep"
    ignored_nm.mkdir(parents=True)
    for idx in range(200):
        (ignored_nm / f"chunk_{idx}.js").write_text("export default 1;\n", encoding="utf-8")

    result = scan_repository(tmp_path)
    assert result.scanned_file_count == 500
    assert result.skipped_file_count == 0
    assert result.extension_counts == {".py": 500}
    assert result.ignored_directories == ["node_modules"]


def test_scanned_file_backward_compatible_six_arg_construction(tmp_path: Path) -> None:
    sf = ScannedFile(
        "app/main.py",
        tmp_path / "app" / "main.py",
        ".py",
        "python",
        2,
        "a = 1\nb = 2\n",
    )
    assert sf.filename == "main.py"
    assert sf.category == "other"
    assert sf.is_readable is True
    assert sf.is_special_file is False
    assert sf.scan_status == "scanned"
