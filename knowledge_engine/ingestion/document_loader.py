"""Documentation and configuration file loader with secret redaction."""

from __future__ import annotations

import logging
from pathlib import Path

from knowledge_engine.ingestion.file_loader import LoadedFile, detect_file_kind_and_language
from shared.utilities import redact_secrets

logger = logging.getLogger(__name__)


def _extract_pdf_text(file_path: Path) -> str:
    from pypdf import PdfReader

    reader = PdfReader(str(file_path))
    pages: list[str] = []
    for idx, page in enumerate(reader.pages, start=1):
        text = (page.extract_text() or "").strip()
        if text:
            pages.append(f"[Page {idx}]\n{text}")
    return "\n\n".join(pages)


def _extract_docx_text(file_path: Path) -> str:
    from docx import Document

    doc = Document(str(file_path))
    parts: list[str] = [p.text.strip() for p in doc.paragraphs if p.text and p.text.strip()]
    for table in doc.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells if cell.text and cell.text.strip()]
            if cells:
                parts.append(" | ".join(cells))
    return "\n".join(parts)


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

    language = detected[1]
    if language == "pdf":
        raw = _extract_pdf_text(file_path)
    elif language == "docx":
        raw = _extract_docx_text(file_path)
    else:
        raw = file_path.read_text(encoding="utf-8", errors="replace")

    if not raw.strip():
        logger.info("Skipping empty extracted document '%s'.", file_path.name)
        return None

    redacted = redact_secrets(raw)
    return LoadedFile(
        relative_path=file_path.relative_to(root).as_posix(),
        absolute_path=file_path,
        extension=file_path.suffix.lower(),
        language=language,
        kind=detected[0],
        content=redacted,
        size_bytes=file_path.stat().st_size,
    )
