"""Lightweight cross-signal reranker prioritizing symbol and path exact matches."""

from __future__ import annotations

import re

from shared.schemas import RetrievalChunk

_TOKEN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


class HybridReranker:
    """Reranks hybrid retrieval results by symbol, path, and phrase alignment."""

    def rerank(
        self, query: str, chunks: list[RetrievalChunk], *, top_k: int = 5
    ) -> list[RetrievalChunk]:
        if not chunks or not query or not query.strip() or top_k <= 0:
            return []
        query_lower = query.strip().lower()
        query_terms = {t.lower() for t in _TOKEN_RE.findall(query) if len(t) > 2}

        rescored: list[RetrievalChunk] = []
        for ch in chunks:
            bonus = 0.0
            path_lower = ch.file_path.lower()
            symbol_lower = str(ch.metadata.get("symbol_name", "")).lower()
            content_lower = ch.content.lower()

            if query_lower in content_lower:
                bonus += 0.25
            for term in query_terms:
                if term in path_lower:
                    bonus += 0.12
                if symbol_lower and term in symbol_lower:
                    bonus += 0.15

            rescored.append(
                ch.model_copy(update={"score": round(min(1.0, ch.score + bonus), 6)})
            )

        rescored.sort(key=lambda item: item.score, reverse=True)
        return rescored[:top_k]
