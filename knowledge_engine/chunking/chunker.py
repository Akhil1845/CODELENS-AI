"""Code-aware chunker preserving source file paths and line ranges."""

from __future__ import annotations

from dataclasses import dataclass

from knowledge_engine.ingestion.file_loader import LoadedFile
from knowledge_engine.parsing.parser import ParsedSegment, parse_loaded_file
from shared.utilities import sha256_text


@dataclass(frozen=True)
class CodeChunk:
    """Indexable chunk with provenance metadata."""

    chunk_id: str
    project_id: str
    document_id: str
    file_path: str
    language: str
    kind: str
    symbol_name: str | None
    line_start: int
    line_end: int
    content: str
    content_hash: str


def chunk_loaded_file(
    *,
    project_id: str,
    document_id: str,
    loaded: LoadedFile,
    max_lines: int = 80,
    overlap_lines: int = 10,
) -> list[CodeChunk]:
    """Split a loaded file into bounded, line-referenced chunks."""
    segments = parse_loaded_file(loaded)
    chunks: list[CodeChunk] = []
    chunk_index = 0

    for segment in segments:
        seg_lines = segment.text.splitlines()
        if not seg_lines:
            continue

        if len(seg_lines) <= max_lines:
            chunk_text = "\n".join(seg_lines).strip()
            if not chunk_text:
                continue
            chunk_index += 1
            chunks.append(
                _build_chunk(
                    project_id=project_id,
                    document_id=document_id,
                    loaded=loaded,
                    segment=segment,
                    chunk_index=chunk_index,
                    line_start=segment.line_start,
                    line_end=segment.line_end,
                    content=chunk_text,
                )
            )
            continue

        step = max(1, max_lines - overlap_lines)
        for offset in range(0, len(seg_lines), step):
            window = seg_lines[offset : offset + max_lines]
            chunk_text = "\n".join(window).strip()
            if not chunk_text:
                continue
            chunk_index += 1
            l_start = segment.line_start + offset
            l_end = min(segment.line_end, l_start + len(window) - 1)
            chunks.append(
                _build_chunk(
                    project_id=project_id,
                    document_id=document_id,
                    loaded=loaded,
                    segment=segment,
                    chunk_index=chunk_index,
                    line_start=l_start,
                    line_end=l_end,
                    content=chunk_text,
                )
            )
            if l_end >= segment.line_end:
                break

    return chunks


def _build_chunk(
    *,
    project_id: str,
    document_id: str,
    loaded: LoadedFile,
    segment: ParsedSegment,
    chunk_index: int,
    line_start: int,
    line_end: int,
    content: str,
) -> CodeChunk:
    return CodeChunk(
        chunk_id=f"{project_id}:{document_id}:{chunk_index}",
        project_id=project_id,
        document_id=document_id,
        file_path=loaded.relative_path,
        language=loaded.language,
        kind=loaded.kind,
        symbol_name=segment.symbol_name,
        line_start=line_start,
        line_end=line_end,
        content=content,
        content_hash=sha256_text(content),
    )
