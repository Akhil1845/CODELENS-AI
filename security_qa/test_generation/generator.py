"""Pytest draft generator grounded in discovered AST functions (never fakes test execution)."""

from __future__ import annotations

from pathlib import Path

from code_engine.ast.python_ast import parse_python_ast
from shared.constants import IGNORED_DIRECTORIES
from shared.enums import EvidenceStatus


def generate_pytest_drafts(
    project_id: str, project_path: Path, *, target_file: str | None = None
) -> dict[str, object]:
    """Generate starter pytest templates for top-level functions found via AST."""
    if not project_path.exists():
        return {
            "project_id": project_id,
            "status": EvidenceStatus.NOT_DETECTED.value,
            "drafts": [],
        }

    drafts: list[dict[str, str]] = []
    candidates = sorted(project_path.rglob("*.py"))
    for item in candidates:
        if any(part in IGNORED_DIRECTORIES for part in item.parts):
            continue
        rel = item.relative_to(project_path).as_posix()
        if target_file and rel != target_file:
            continue
        if item.name.startswith("test_"):
            continue
        ast_res = parse_python_ast(rel, item.read_text(encoding="utf-8", errors="replace"))
        funcs = [s for s in ast_res.symbols if s.kind == "function" and not s.name.startswith("_")]
        if not funcs:
            continue
        module_import = rel[:-3].replace("/", ".")
        lines = [
            f'"""Draft unit tests for {rel} (generated from AST; review and assert expected behavior)."""',
            f"from {module_import} import {', '.join(f.name for f in funcs[:6])}",
            "",
        ]
        for fn in funcs[:6]:
            lines.extend(
                [
                    f"def test_{fn.name}_smoke() -> None:",
                    f"    # TODO: supply valid inputs and verify return contract for {fn.name}",
                    f"    assert callable({fn.name})",
                    "",
                ]
            )
        drafts.append(
            {
                "source_file": rel,
                "suggested_test_file": f"tests/test_{item.stem}.py",
                "content": "\n".join(lines),
            }
        )
        if len(drafts) >= 10:
            break

    return {
        "project_id": project_id,
        "status": EvidenceStatus.SOURCE_CONFIRMED.value if drafts else EvidenceStatus.NOT_DETECTED.value,
        "note": "Generated drafts are unexecuted templates requiring developer assertions.",
        "drafts": drafts,
    }
