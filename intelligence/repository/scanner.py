"""Static repository directory and source file scanner."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from shared.constants import (
    IGNORED_DIRECTORIES,
    SUPPORTED_CODE_EXTENSIONS,
    SUPPORTED_CONFIG_EXTENSIONS,
    SUPPORTED_DOC_EXTENSIONS,
)


@dataclass(frozen=True)
class ScannedFile:
    relative_path: str
    absolute_path: Path
    extension: str
    language: str
    line_count: int
    content: str


def scan_repository_files(project_path: Path | str, *, max_bytes: int = 1024 * 1024) -> list[ScannedFile]:
    """Walk workspace safely and read text/code files for static intelligence inspection."""
    root = Path(project_path).resolve()
    if not root.exists() or not root.is_dir():
        return []

    ext_map = {
        **SUPPORTED_CODE_EXTENSIONS,
        **SUPPORTED_CONFIG_EXTENSIONS,
        **SUPPORTED_DOC_EXTENSIONS,
    }
    scanned: list[ScannedFile] = []
    for item in sorted(root.rglob("*")):
        if not item.is_file() or item.is_symlink():
            continue
        if any(part in IGNORED_DIRECTORIES for part in item.parts):
            continue
        if item.stat().st_size > max_bytes:
            continue
        ext = item.suffix.lower()
        language = ext_map.get(ext)
        if not language and item.name not in {"Dockerfile", "Makefile", "requirements.txt", "go.mod"}:
            continue
        content = item.read_text(encoding="utf-8", errors="replace")
        scanned.append(
            ScannedFile(
                relative_path=item.relative_to(root).as_posix(),
                absolute_path=item,
                extension=ext,
                language=language or item.name.lower(),
                line_count=content.count("\n") + (1 if content else 0),
                content=content,
            )
        )
    return scanned
