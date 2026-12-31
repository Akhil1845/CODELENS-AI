"""Read-only project file tools for agents (path-confined, size-capped, secret-redacted)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from shared.exceptions import PathTraversalError
from shared.utilities import redact_secrets, safe_resolve_path

DEFAULT_MAX_BYTES = 64_000
_SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build"}


@dataclass(frozen=True)
class FileSnapshot:
    path: str
    exists: bool
    content: str = ""
    truncated: bool = False
    error: str | None = None


def read_project_file(
    project_root: str | Path, relative_path: str, *, max_bytes: int = DEFAULT_MAX_BYTES
) -> FileSnapshot:
    """Read a UTF-8 text file inside ``project_root``; never raises for user-supplied paths."""
    try:
        target = safe_resolve_path(project_root, relative_path)
    except PathTraversalError as exc:
        return FileSnapshot(path=relative_path, exists=False, error=str(exc))
    rel = target.relative_to(Path(project_root).resolve()).as_posix()
    if not target.is_file():
        return FileSnapshot(path=rel, exists=False)
    try:
        raw = target.read_bytes()
    except OSError as exc:
        return FileSnapshot(path=rel, exists=True, error=f"{type(exc).__name__}: {exc}")
    truncated = len(raw) > max_bytes
    text = raw[:max_bytes].decode("utf-8", errors="replace")
    return FileSnapshot(path=rel, exists=True, content=redact_secrets(text), truncated=truncated)


def list_project_files(
    project_root: str | Path, pattern: str = "**/*", *, limit: int = 500
) -> list[str]:
    """List project-relative file paths matching ``pattern``, skipping vendored/build dirs."""
    root = Path(project_root).resolve()
    if not root.is_dir():
        return []
    results: list[str] = []
    for path in sorted(root.glob(pattern)):
        if not path.is_file():
            continue
        try:
            resolved = path.resolve()
            resolved.relative_to(root)
        except ValueError:
            continue
        rel = path.relative_to(root)
        if any(part in _SKIP_DIRS for part in rel.parts):
            continue
        results.append(rel.as_posix())
        if len(results) >= limit:
            break
    return results
