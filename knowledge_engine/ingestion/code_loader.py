"""Code file loader applying secret redaction prior to parsing/chunking."""

from __future__ import annotations

from pathlib import Path

from knowledge_engine.ingestion.file_loader import LoadedFile, detect_file_kind_and_language
from shared.utilities import redact_secrets


def load_code_file(root: Path, file_path: Path) -> LoadedFile | None:
    """Load a source code file as UTF-8 with secrets redacted."""
    detected = detect_file_kind_and_language(file_path)
    if not detected or detected[0] != "code":
        return None
    raw = file_path.read_text(encoding="utf-8", errors="replace")
    redacted = redact_secrets(raw)
    return LoadedFile(
        relative_path=file_path.relative_to(root).as_posix(),
        absolute_path=file_path,
        extension=file_path.suffix.lower(),
        language=detected[1],
        kind="code",
        content=redacted,
        size_bytes=file_path.stat().st_size,
    )
