"""Code and document structural parser preserving line spans."""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass

from knowledge_engine.ingestion.file_loader import LoadedFile


@dataclass(frozen=True)
class ParsedSegment:
    """Logical code or document block with exact 1-based line numbers."""

    symbol_name: str | None
    kind: str  # function | class | heading | module
    line_start: int
    line_end: int
    text: str


_JS_TS_JAVA_PATTERN = re.compile(
    r"^\s*(?:export\s+)?(?:async\s+)?(?:function|class|interface|type)\s+([A-Za-z_][A-Za-z0-9_]*)"
)
_MD_HEADING_PATTERN = re.compile(r"^(#{1,4})\s+(.+)$")


def parse_loaded_file(loaded: LoadedFile) -> list[ParsedSegment]:
    """Parse a loaded file into logical structural segments with preserved line spans."""
    lines = loaded.content.splitlines()
    if not lines:
        return []

    if loaded.language == "python":
        segments = _parse_python_segments(loaded.content, lines)
        if segments:
            return segments

    if loaded.language in {"javascript", "typescript", "java"}:
        segments = _parse_brace_language_segments(lines)
        if segments:
            return segments

    if loaded.language == "markdown":
        segments = _parse_markdown_segments(lines)
        if segments:
            return segments

    return [
        ParsedSegment(
            symbol_name=None,
            kind="module",
            line_start=1,
            line_end=len(lines),
            text="\n".join(lines),
        )
    ]


def _parse_python_segments(content: str, lines: list[str]) -> list[ParsedSegment]:
    try:
        tree = ast.parse(content)
    except SyntaxError:
        return []

    top_nodes = [
        node
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        and getattr(node, "end_lineno", None) is not None
    ]
    if not top_nodes:
        return []

    segments: list[ParsedSegment] = []
    cursor = 1
    for node in top_nodes:
        start = node.lineno
        end = node.end_lineno or start
        if start > cursor:
            preamble = "\n".join(lines[cursor - 1 : start - 1]).strip()
            if preamble:
                segments.append(
                    ParsedSegment(
                        symbol_name="module_header",
                        kind="module",
                        line_start=cursor,
                        line_end=start - 1,
                        text="\n".join(lines[cursor - 1 : start - 1]),
                    )
                )
        kind = "class" if isinstance(node, ast.ClassDef) else "function"
        segments.append(
            ParsedSegment(
                symbol_name=node.name,
                kind=kind,
                line_start=start,
                line_end=end,
                text="\n".join(lines[start - 1 : end]),
            )
        )
        cursor = end + 1

    if cursor <= len(lines):
        tail = "\n".join(lines[cursor - 1 :]).strip()
        if tail:
            segments.append(
                ParsedSegment(
                    symbol_name="module_footer",
                    kind="module",
                    line_start=cursor,
                    line_end=len(lines),
                    text="\n".join(lines[cursor - 1 :]),
                )
            )
    return segments


def _parse_brace_language_segments(lines: list[str]) -> list[ParsedSegment]:
    markers: list[tuple[int, str]] = []
    for idx, line in enumerate(lines, start=1):
        match = _JS_TS_JAVA_PATTERN.match(line)
        if match:
            markers.append((idx, match.group(1)))
    if not markers:
        return []

    segments: list[ParsedSegment] = []
    if markers[0][0] > 1:
        segments.append(
            ParsedSegment(
                symbol_name="module_header",
                kind="module",
                line_start=1,
                line_end=markers[0][0] - 1,
                text="\n".join(lines[: markers[0][0] - 1]),
            )
        )
    for i, (start, name) in enumerate(markers):
        end = (markers[i + 1][0] - 1) if i + 1 < len(markers) else len(lines)
        segments.append(
            ParsedSegment(
                symbol_name=name,
                kind="symbol",
                line_start=start,
                line_end=end,
                text="\n".join(lines[start - 1 : end]),
            )
        )
    return segments


def _parse_markdown_segments(lines: list[str]) -> list[ParsedSegment]:
    headings: list[tuple[int, str]] = []
    for idx, line in enumerate(lines, start=1):
        match = _MD_HEADING_PATTERN.match(line)
        if match:
            headings.append((idx, match.group(2).strip()))
    if not headings:
        return []

    segments: list[ParsedSegment] = []
    if headings[0][0] > 1:
        segments.append(
            ParsedSegment(
                symbol_name="preamble",
                kind="heading",
                line_start=1,
                line_end=headings[0][0] - 1,
                text="\n".join(lines[: headings[0][0] - 1]),
            )
        )
    for i, (start, title) in enumerate(headings):
        end = (headings[i + 1][0] - 1) if i + 1 < len(headings) else len(lines)
        segments.append(
            ParsedSegment(
                symbol_name=title,
                kind="heading",
                line_start=start,
                line_end=end,
                text="\n".join(lines[start - 1 : end]),
            )
        )
    return segments
