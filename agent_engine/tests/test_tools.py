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


def test_patch_tools_build_diffs_and_reject_escapes(tmp_path: Path) -> None:
    from agent_engine.tools.patch_tools import parse_file_blocks, proposals_from_llm_text

    (tmp_path / "app.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
    llm_text = (
        "Here is the fix.\n"
        "```python path=app.py\ndef add(a, b):\n    return a + b\n```\n"
        "Use + instead of -.\n"
        "```python path=tests/test_app.py\nfrom app import add\n\n\n"
        "def test_add():\n    assert add(1, 2) == 3\n```\n"
        "New regression test.\n"
        "```text path=../escape.txt\nnope\n```\n"
    )
    assert [p for p, _ in parse_file_blocks(llm_text)] == [
        "app.py",
        "tests/test_app.py",
        "../escape.txt",
    ]
    proposals, errors = proposals_from_llm_text(tmp_path, llm_text)
    by_path = {p.file_path: p for p in proposals}
    assert by_path["app.py"].change_type == "modify"
    assert "-    return a - b" in by_path["app.py"].diff
    assert "+    return a + b" in by_path["app.py"].diff
    assert by_path["app.py"].explanation == "Use + instead of -."
    assert by_path["tests/test_app.py"].change_type == "create"
    assert all(p.applied is False and p.requires_approval for p in proposals)
    assert len(errors) == 1 and "outside project" in errors[0]
    assert (tmp_path / "app.py").read_text(encoding="utf-8").endswith("a - b\n")
    assert not (tmp_path / "tests").exists()


def test_parse_file_blocks_handles_text_without_blocks() -> None:
    from agent_engine.tools.patch_tools import parse_file_blocks

    assert parse_file_blocks("no code here") == []
    assert parse_file_blocks("```python\nprint(1)\n```") == []


def test_parse_pytest_report_counts_and_failures() -> None:
    from agent_engine.tools.test_report import parse_pytest_report

    report = (
        "tests/test_a.py ..F\n"
        "FAILED tests/test_a.py::test_div - ZeroDivisionError: division by zero\n"
        "ERROR tests/test_b.py::test_db\n"
        "==== 1 failed, 2 passed, 1 error, 3 skipped in 0.42s ====\n"
    )
    parsed = parse_pytest_report(report)
    assert parsed["recognized"] is True
    assert (parsed["passed"], parsed["failed"], parsed["errors"], parsed["skipped"]) == (2, 1, 1, 3)
    assert parsed["duration_seconds"] == 0.42
    assert parsed["failures"][0] == {
        "kind": "failed",
        "test": "tests/test_a.py::test_div",
        "reason": "ZeroDivisionError: division by zero",
    }
    assert parsed["failures"][1]["reason"] is None

    unknown = parse_pytest_report("random log text")
    assert unknown["recognized"] is False
    assert unknown["passed"] == 0 and unknown["failures"] == []


def test_patch_tools_empty_block_and_last_duplicate_explanation() -> None:
    from agent_engine.tools.patch_tools import explanation_after_block, parse_file_blocks

    text = (
        "```python path=pkg/__init__.py\n```\n"
        "Empty init.\n"
        "```python path=a.py\nv1\n```\n"
        "First explanation.\n"
        "```python path=a.py\nv2\n```\n"
        "Second explanation.\n"
    )
    assert parse_file_blocks(text) == [("pkg/__init__.py", ""), ("a.py", "v2\n")]
    assert explanation_after_block(text, "a.py") == "Second explanation."


def test_list_project_files_skips_escaping_symlinks(tmp_path: Path) -> None:
    from agent_engine.tools.file_tools import list_project_files

    root = tmp_path / "proj"
    root.mkdir()
    (root / "ok.py").write_text("x = 1\n", encoding="utf-8")
    outside = tmp_path / "secret.txt"
    outside.write_text("top-secret\n", encoding="utf-8")
    link = root / "escape.txt"
    try:
        link.symlink_to(outside)
    except OSError:
        return
    assert list_project_files(root) == ["ok.py"]
