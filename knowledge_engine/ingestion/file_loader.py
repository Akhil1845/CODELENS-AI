"""Project file discovery and safe loading for RAG ingestion."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from shared.constants import (
    ALL_INDEXABLE_EXTENSIONS,
    DEFAULT_MAX_INDEX_FILE_BYTES,
    IGNORED_DIRECTORIES,
    SUPPORTED_CODE_EXTENSIONS,
    SUPPORTED_CONFIG_EXTENSIONS,
    SUPPORTED_DOC_EXTENSIONS,
)
from shared.utilities import safe_resolve_path


@dataclass(frozen=True)
class LoadedFile:
    """Represents a safely loaded source or documentation file."""

    relative_path: str
    absolute_path: Path
    extension: str
    language: str
    kind: str  # code | config | document
    content: str
    size_bytes: int


def detect_file_kind_and_language(path: Path) -> tuple[str, str] | None:
    """Detect whether a file is supported code, config, or documentation."""
    ext = path.suffix.lower()
    if ext == ".pdf":
        return "document", "pdf"
    if ext == ".docx":
        return "document", "docx"
    if ext in SUPPORTED_CODE_EXTENSIONS:
        return "code", SUPPORTED_CODE_EXTENSIONS[ext]
    if ext in SUPPORTED_CONFIG_EXTENSIONS:
        return "config", SUPPORTED_CONFIG_EXTENSIONS[ext]
    if ext in SUPPORTED_DOC_EXTENSIONS:
        return "document", SUPPORTED_DOC_EXTENSIONS[ext]
    if path.name in {"Dockerfile", "Makefile", "Procfile"}:
        return "config", path.name.lower()
    return None


def discover_project_files(
    project_path: Path | str,
    *,
    max_file_bytes: int = DEFAULT_MAX_INDEX_FILE_BYTES,
) -> tuple[list[Path], list[str]]:
    """Walk project_path safely and return indexable file paths plus skipped descriptions."""
    root = Path(project_path).resolve()
    if not root.exists() or not root.is_dir():
        return [], [f"Project path does not exist or is not a directory: {project_path}"]

    candidates: list[Path] = []
    skipped: list[str] = []

    for item in sorted(root.rglob("*")):
        if not item.is_file():
            continue
        if any(part in IGNORED_DIRECTORIES for part in item.parts):
            continue
        if item.is_symlink():
            skipped.append(f"Skipped symlink: {item}")
            continue
        safe_resolve_path(root, item)
        detected = detect_file_kind_and_language(item)
        if not detected and item.suffix.lower() not in ALL_INDEXABLE_EXTENSIONS:
            skipped.append(f"Unsupported file type: {item.relative_to(root).as_posix()}")
            continue
        size = item.stat().st_size
        if size == 0:
            skipped.append(f"Empty file: {item.relative_to(root).as_posix()}")
            continue
        if size > max_file_bytes:
            skipped.append(
                f"Exceeded max size ({size} > {max_file_bytes} bytes): "
                f"{item.relative_to(root).as_posix()}"
            )
            continue
        candidates.append(item)

    return candidates, skipped
