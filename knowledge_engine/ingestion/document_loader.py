"""Documentation, PDF, DOCX, and configuration file loader with secret redaction."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
import zipfile
import zlib
from pathlib import Path

from knowledge_engine.ingestion.file_loader import LoadedFile, detect_file_kind_and_language
from shared.utilities import redact_secrets


def extract_docx_text(file_path: Path) -> str:
    """Extract text from a .docx archive with section markers (python-docx or stdlib fallback)."""
    try:
        import docx  # type: ignore[import-not-found]

        document = docx.Document(str(file_path))
        paragraphs = [p.text.strip() for p in document.paragraphs if p.text and p.text.strip()]
        return "\n".join(f"[Section {i}] {p}" for i, p in enumerate(paragraphs, start=1))
    except ImportError:
        pass
    except Exception:
        return ""

    try:
        with zipfile.ZipFile(file_path, "r") as zf:
            if "word/document.xml" not in zf.namelist():
                return ""
            xml_bytes = zf.read("word/document.xml")
        root = ET.fromstring(xml_bytes)  # noqa: S314
        paragraphs: list[str] = []
        for p_elem in root.iter():
            if p_elem.tag.endswith("}p") or p_elem.tag == "p":
                texts = [
                    t.text for t in p_elem.iter()
                    if (t.tag.endswith("}t") or t.tag == "t") and t.text
                ]
                joined = "".join(texts).strip()
                if joined:
                    paragraphs.append(joined)
        return "\n".join(f"[Section {i}] {p}" for i, p in enumerate(paragraphs, start=1))
    except (zipfile.BadZipFile, ET.ParseError, OSError):
        return ""


def extract_pdf_text(file_path: Path) -> str:
    """Extract text from a .pdf file with [Page N] markers (pypdf or stdlib stream fallback)."""
    try:
        import pypdf  # type: ignore[import-not-found]

        reader = pypdf.PdfReader(str(file_path))
        pages: list[str] = []
        for idx, page in enumerate(reader.pages, start=1):
            text = (page.extract_text() or "").strip()
            if text:
                pages.append(f"[Page {idx}]\n{text}")
        return "\n\n".join(pages)
    except ImportError:
        pass
    except Exception:
        return ""

    try:
        raw = file_path.read_bytes()
        if not raw.startswith(b"%PDF"):
            return ""
        chunks: list[str] = []
        # Extract literal strings from uncompressed or FlateDecode streams
        for stream_match in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", raw, re.DOTALL):
            stream_data = stream_match.group(1)
            try:
                decoded = zlib.decompress(stream_data)
            except zlib.error:
                decoded = stream_data
            text_parts = re.findall(rb"\(([^()\\]*(?:\\.[^()\\]*)*)\)\s*Tj", decoded)
            if text_parts:
                page_txt = " ".join(
                    p.decode("latin-1", errors="ignore").replace("\\(", "(").replace("\\)", ")")
                    for p in text_parts
                ).strip()
                if page_txt:
                    chunks.append(page_txt)
        if not chunks:
            # Fallback: uncompressed Tj operators outside explicit stream markers
            text_parts = re.findall(rb"\(([^()\\]*(?:\\.[^()\\]*)*)\)\s*Tj", raw)
            if text_parts:
                page_txt = " ".join(p.decode("latin-1", errors="ignore") for p in text_parts).strip()
                if page_txt:
                    chunks.append(page_txt)
        return "\n\n".join(f"[Page {i}]\n{c}" for i, c in enumerate(chunks, start=1))
    except OSError:
        return ""


def load_document_file(root: Path, file_path: Path) -> LoadedFile | None:
    """Load a documentation, PDF, DOCX, or config file with secrets redacted."""
    detected = detect_file_kind_and_language(file_path)
    if not detected or detected[0] not in {"document", "config"}:
        return None
    if file_path.name == ".env" or (
        file_path.name.startswith(".env.") and not file_path.name.endswith(".example")
    ):
        return None

    lang = detected[1]
    if lang == "pdf":
        raw = extract_pdf_text(file_path)
    elif lang == "docx":
        raw = extract_docx_text(file_path)
    else:
        raw = file_path.read_text(encoding="utf-8", errors="replace")

    if not raw.strip():
        return None

    redacted = redact_secrets(raw)
    return LoadedFile(
        relative_path=file_path.relative_to(root).as_posix(),
        absolute_path=file_path,
        extension=file_path.suffix.lower(),
        language=lang,
        kind=detected[0],
        content=redacted,
        size_bytes=file_path.stat().st_size,
    )
