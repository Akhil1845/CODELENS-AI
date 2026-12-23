"""Documentation and configuration file loader with secret redaction."""

from __future__ import annotations

from pathlib import Path

from knowledge_engine.ingestion.file_loader import LoadedFile, detect_file_kind_and_language
from shared.utilities import redact_secrets


def load_document_file(root: Path, file_path: Path) -> LoadedFile | None:
    """Load a documentation or config file as UTF-8 with secrets redacted."""
    detected = detect_file_kind_and_language(file_path)
    if not detected or detected[0] not in {"document", "config"}:
        return None
    # Skip .env* files completely so secrets never enter vector storage
    if file_path.name == ".env" or (
        file_path.name.startswith(".env.") and not file_path.name.endswith(".example")
    ):
        return None
    raw = file_path.read_text(encoding="utf-8", errors="replace")
    redacted = redact_secrets(raw)
    return LoadedFile(
        relative_path=file_path.relative_to(root).as_posix(),
        absolute_path=file_path,
        extension=file_path.suffix.lower(),
        language=detected[1],
        kind=detected[0],
        content=redacted,
        size_bytes=file_path.stat().st_size,
    )
