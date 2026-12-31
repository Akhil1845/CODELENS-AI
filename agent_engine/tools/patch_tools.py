"""Proposed-patch helpers. Patches are only ever *proposed* as unified diffs; never applied."""

from __future__ import annotations

import difflib
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from agent_engine.tools.file_tools import read_project_file
from shared.exceptions import PathTraversalError
from shared.utilities import safe_resolve_path

# Matches fenced blocks whose info string carries ``path=...`` or ``file=...``.
_FILE_BLOCK = re.compile(
    r"```[^\n`]*?\b(?:path|file)=(?P<path>[^\s`]+)[^\n]*\r?\n(?:```|(?P<body>.*?)\r?\n```)",
    re.DOTALL,
)

FILE_BLOCK_INSTRUCTIONS = (
    "Return every new or modified file as a complete fenced code block whose info string "
    "contains path=<project-relative path>, for example:\n"
    "```python path=src/example.py\n<full file content>\n```\n"
    "Follow each block with a one-paragraph explanation of the change."
)


class ProposedFileChange(BaseModel):
    file_path: str
    change_type: Literal["create", "modify"]
    diff: str
    proposed_content: str
    explanation: str = ""
    applied: bool = False
    requires_approval: bool = True
    original_truncated: bool = False


def parse_file_blocks(text: str) -> list[tuple[str, str]]:
    """Extract ``(path, content)`` pairs from fenced blocks; later duplicates win."""
    blocks: dict[str, str] = {}
    for match in _FILE_BLOCK.finditer(text or ""):
        path = match.group("path").strip().strip("'\"")
        if path:
            body = match.group("body")
            blocks[path] = f"{body.replace('\r\n', '\n')}\n" if body is not None else ""
    return list(blocks.items())


def explanation_after_block(text: str, path: str) -> str:
    """Return the prose following the last fenced block for ``path`` (matches duplicate policy)."""
    last_explanation = ""
    for match in _FILE_BLOCK.finditer(text or ""):
        if match.group("path").strip().strip("'\"") == path:
            tail = text[match.end() :]
            nxt = tail.find("```")
            last_explanation = (tail if nxt == -1 else tail[:nxt]).strip()
    return last_explanation


def build_unified_diff(file_path: str, original: str, proposed: str) -> str:
    return "".join(
        difflib.unified_diff(
            original.splitlines(keepends=True),
            proposed.splitlines(keepends=True),
            fromfile=f"a/{file_path}" if original else "/dev/null",
            tofile=f"b/{file_path}",
        )
    )


def build_proposed_change(
    project_root: str | Path, file_path: str, proposed_content: str, explanation: str = ""
) -> ProposedFileChange:
    """Diff ``proposed_content`` against the current file. Raises on paths outside the root."""
    root = Path(project_root).resolve()
    target = safe_resolve_path(root, file_path)
    rel = target.relative_to(root).as_posix()
    snapshot = read_project_file(root, rel)
    if snapshot.error:
        raise OSError(f"Cannot read existing file '{rel}': {snapshot.error}")
    original = snapshot.content if snapshot.exists else ""
    return ProposedFileChange(
        file_path=rel,
        change_type="modify" if snapshot.exists else "create",
        diff=build_unified_diff(rel, original, proposed_content),
        proposed_content=proposed_content,
        explanation=explanation,
        original_truncated=snapshot.truncated,
    )


def proposals_from_llm_text(
    project_root: str | Path, text: str
) -> tuple[list[ProposedFileChange], list[str]]:
    """Convert LLM output into proposed changes, reporting (not hiding) rejected paths."""
    proposals: list[ProposedFileChange] = []
    errors: list[str] = []
    for path, content in parse_file_blocks(text):
        try:
            change = build_proposed_change(
                project_root, path, content, explanation_after_block(text, path)
            )
        except PathTraversalError as exc:
            errors.append(f"Rejected proposed file outside project: {exc}")
            continue
        except OSError as exc:
            errors.append(f"Skipped proposed file '{path}': {exc}")
            continue
        if change.change_type == "modify" and not change.diff:
            errors.append(f"Proposed content for '{change.file_path}' is identical; skipped.")
            continue
        proposals.append(change)
    return proposals, errors
