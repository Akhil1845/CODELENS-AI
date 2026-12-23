"""Citation builder generating verifiable source references from retrieved chunks."""

from __future__ import annotations

from shared.schemas import Citation, RetrievalChunk


def build_citations(chunks: list[RetrievalChunk], *, max_excerpt_chars: int = 240) -> list[Citation]:
    """Convert RetrievalChunk objects into immutable Citation metadata."""
    citations: list[Citation] = []
    for ch in chunks:
        excerpt = " ".join(ch.content.strip().split())
        if len(excerpt) > max_excerpt_chars:
            excerpt = excerpt[: max_excerpt_chars - 3] + "..."
        citations.append(
            Citation(
                project_id=ch.project_id,
                document_id=ch.document_id,
                file_path=ch.file_path,
                line_start=ch.line_start,
                line_end=ch.line_end,
                chunk_id=ch.chunk_id,
                score=ch.score,
                excerpt=excerpt,
                content_hash=str(ch.metadata.get("content_hash", "")),
            )
        )
    return citations
