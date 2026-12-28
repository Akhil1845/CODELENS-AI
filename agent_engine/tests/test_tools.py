"""Tests for agent file and patch tools."""

from __future__ import annotations

from pathlib import Path

from agent_engine.tools.file_tools import list_project_files, read_project_file


def test_read_project_file_confines_paths_and_redacts(tmp_path: Path) -> None:
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "mod.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    (tmp_path / "big.txt").write_text("x" * 100, encoding="utf-8")

    snap = read_project_file(tmp_path, "pkg/mod.py")
    assert snap.exists and snap.path == "pkg/mod.py"
    assert "def f()" in snap.content

    missing = read_project_file(tmp_path, "nope.py")
    assert missing.exists is False and missing.error is None

    escaped = read_project_file(tmp_path, "../outside.py")
    assert escaped.exists is False
    assert escaped.error is not None

    capped = read_project_file(tmp_path, "big.txt", max_bytes=10)
    assert capped.truncated is True and len(capped.content) == 10


def test_list_project_files_skips_vendored_dirs(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("", encoding="utf-8")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "b.js").write_text("", encoding="utf-8")
    assert list_project_files(tmp_path) == ["src/a.py"]
    assert list_project_files(tmp_path, "**/*.js") == []
