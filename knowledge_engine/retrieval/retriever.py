"""Hybrid semantic + lexical retrieval engine strictly scoped by project_id."""

from __future__ import annotations

import re

from knowledge_engine.embeddings.providers import EmbeddingProvider
from knowledge_engine.vector_store.chroma_store import VectorStoreAdapter
from shared.exceptions import ProjectIsolationError
from shared.schemas import RetrievalChunk
from shared.utilities import validate_project_id

_TOKEN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|\d+")


def _tokenize(text: str) -> set[str]:
    return {tok.lower() for tok in _TOKEN_RE.findall(text) if len(tok) > 1}


class HybridRetriever:
    """Combines vector similarity search with keyword overlap scoring."""

    def __init__(
        self,
        *,
        embedder: EmbeddingProvider,
        vector_store: VectorStoreAdapter,
    ) -> None:
        self.embedder = embedder
        self.vector_store = vector_store

    def retrieve(
        self,
        project_id: str,
        query: str,
        *,
        top_k: int = 5,
        file_filter: str | None = None,
        language_filter: str | None = None,
        kind_filter: str | None = None,
    ) -> list[RetrievalChunk]:
        pid = validate_project_id(project_id)
        if not query or not query.strip() or top_k <= 0:
            return []
        query_vec = self.embedder.embed_query(query)
        vector_hits = self.vector_store.query(
            pid,
            query_vec,
            top_k=max(top_k * 2, 10),
            file_filter=file_filter,
            language_filter=language_filter,
            kind_filter=kind_filter,
        )
        all_chunks = self.vector_store.list_project_chunks(pid)

        query_tokens = _tokenize(query)
        merged: dict[str, RetrievalChunk] = {}

        for hit in vector_hits:
            if hit.project_id != pid:
                raise ProjectIsolationError("Vector hit violated project isolation.")
            merged[hit.chunk_id] = hit

        for ch in all_chunks:
            if ch.project_id != pid:
                raise ProjectIsolationError("Lexical scan violated project isolation.")
            if file_filter and ch.file_path != file_filter:
                continue
            if language_filter and ch.language != language_filter:
                continue
            if kind_filter and ch.metadata.get("kind") != kind_filter:
                continue
            chunk_tokens = _tokenize(f"{ch.file_path} {ch.content}")
            overlap = len(query_tokens & chunk_tokens)
            if overlap == 0:
                continue
            lexical_score = overlap / max(1, len(query_tokens))
            if ch.chunk_id in merged:
                existing = merged[ch.chunk_id]
                blended = round((0.65 * existing.score) + (0.35 * lexical_score), 6)
                merged[ch.chunk_id] = existing.model_copy(update={"score": blended})
            else:
                merged[ch.chunk_id] = ch.model_copy(update={"score": round(0.4 * lexical_score, 6)})

        ranked = sorted(merged.values(), key=lambda c: c.score, reverse=True)
        return ranked[:top_k]
