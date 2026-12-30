"""Vector store abstraction and primary ChromaDB adapter with strict project isolation."""

from __future__ import annotations

import logging
import math
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from knowledge_engine.chunking.chunker import CodeChunk
from shared.exceptions import ProjectIsolationError
from shared.schemas import RetrievalChunk
from shared.utilities import validate_project_id

logger = logging.getLogger(__name__)
_CHROMA_UPSERT_BATCH_SIZE = 500


class VectorStoreAdapter(ABC):
    """Abstract vector storage interface owned by knowledge_engine/."""

    @property
    @abstractmethod
    def store_name(self) -> str:
        """Identifier of the active vector database implementation."""

    @abstractmethod
    def upsert_chunks(self, project_id: str, chunks: list[CodeChunk], embeddings: list[list[float]]) -> int:
        """Insert or update project-scoped chunks and vectors."""

    @abstractmethod
    def query(
        self,
        project_id: str,
        query_embedding: list[float],
        top_k: int = 5,
        file_filter: str | None = None,
        language_filter: str | None = None,
        kind_filter: str | None = None,
    ) -> list[RetrievalChunk]:
        """Query vectors strictly restricted to project_id."""

    @abstractmethod
    def delete_project(self, project_id: str) -> int:
        """Delete all stored vectors belonging to project_id."""

    @abstractmethod
    def delete_file_chunks(self, project_id: str, file_path: str) -> int:
        """Delete stored vectors for a single file within project_id (incremental indexing)."""

    @abstractmethod
    def list_project_chunks(self, project_id: str) -> list[RetrievalChunk]:
        """Return stored chunks for project_id (used for lexical hybrid matching)."""

    @abstractmethod
    def health_check(self) -> tuple[bool, str]:
        """Verify vector store operational readiness."""


class ChromaVectorStore(VectorStoreAdapter):
    """Primary vector store backed by ChromaDB with metadata-enforced project isolation."""

    COLLECTION_NAME = "codelens_project_chunks"

    def __init__(
        self,
        persist_dir: Path | str = "./storage/chroma",
        host: str = "",
        port: int = 8001,
        embedding_dimension: int | None = None,
    ) -> None:
        import chromadb

        if host:
            self._client = chromadb.HttpClient(host=host, port=port)
            self._mode = f"chromadb_http:{host}:{port}"
        else:
            path = Path(persist_dir).resolve()
            path.mkdir(parents=True, exist_ok=True)
            self._client = chromadb.PersistentClient(path=str(path))
            self._mode = f"chromadb_persistent:{path}"
        collection_name = (
            f"{self.COLLECTION_NAME}_d{embedding_dimension}"
            if embedding_dimension is not None
            else self.COLLECTION_NAME
        )
        self._collection = self._client.get_or_create_collection(
            name=collection_name,
            metadata={"hnsw:space": "cosine"},
        )

    @property
    def store_name(self) -> str:
        return "chromadb"

    def upsert_chunks(self, project_id: str, chunks: list[CodeChunk], embeddings: list[list[float]]) -> int:
        pid = validate_project_id(project_id)
        if not chunks:
            return 0
        for ch in chunks:
            if ch.project_id != pid:
                raise ProjectIsolationError(
                    f"Chunk '{ch.chunk_id}' project_id '{ch.project_id}' != '{pid}'."
                )
        for start in range(0, len(chunks), _CHROMA_UPSERT_BATCH_SIZE):
            batch_chunks = chunks[start : start + _CHROMA_UPSERT_BATCH_SIZE]
            batch_embeddings = embeddings[start : start + _CHROMA_UPSERT_BATCH_SIZE]
            self._collection.upsert(
                ids=[c.chunk_id for c in batch_chunks],
                embeddings=batch_embeddings,
                documents=[c.content for c in batch_chunks],
                metadatas=[
                    {
                        "project_id": pid,
                        "document_id": c.document_id,
                        "file_path": c.file_path,
                        "language": c.language,
                        "kind": c.kind,
                        "symbol_name": c.symbol_name or "",
                        "line_start": c.line_start,
                        "line_end": c.line_end,
                        "content_hash": c.content_hash,
                    }
                    for c in batch_chunks
                ],
            )
        return len(chunks)

    def query(
        self,
        project_id: str,
        query_embedding: list[float],
        top_k: int = 5,
        file_filter: str | None = None,
        language_filter: str | None = None,
        kind_filter: str | None = None,
    ) -> list[RetrievalChunk]:
        pid = validate_project_id(project_id)
        if top_k <= 0:
            return []
        filters: list[dict[str, Any]] = [{"project_id": pid}]
        if file_filter:
            filters.append({"file_path": file_filter})
        if language_filter:
            filters.append({"language": language_filter})
        if kind_filter:
            filters.append({"kind": kind_filter})
        where: dict[str, Any] = filters[0] if len(filters) == 1 else {"$and": filters}

        existing = self._collection.get(where={"project_id": pid}, include=[])
        available_count = len(existing.get("ids") or [])
        if available_count == 0:
            return []

        res = self._collection.query(
            query_embeddings=[query_embedding],
            n_results=min(top_k, available_count),
            where=where,
            include=["documents", "metadatas", "distances"],
        )

        ids = (res.get("ids") or [[]])[0]
        docs = (res.get("documents") or [[]])[0]
        metas = (res.get("metadatas") or [[]])[0]
        dists = (res.get("distances") or [[]])[0]

        results: list[RetrievalChunk] = []
        for cid, doc, meta, dist in zip(ids, docs, metas, dists, strict=False):
            if meta.get("project_id") != pid:
                raise ProjectIsolationError("Cross-project leakage detected during vector query.")
            similarity = max(0.0, 1.0 - float(dist))
            results.append(
                RetrievalChunk(
                    chunk_id=cid,
                    project_id=pid,
                    document_id=str(meta.get("document_id", "")),
                    file_path=str(meta.get("file_path", "")),
                    language=str(meta.get("language", "unknown")),
                    line_start=int(meta.get("line_start", 1)),
                    line_end=int(meta.get("line_end", 1)),
                    content=str(doc),
                    score=round(similarity, 6),
                    metadata=dict(meta),
                )
            )
        return results

    def delete_project(self, project_id: str) -> int:
        pid = validate_project_id(project_id)
        existing = self._collection.get(where={"project_id": pid}, include=[])
        ids = existing.get("ids") or []
        if ids:
            self._collection.delete(ids=ids)
        return len(ids)

    def delete_file_chunks(self, project_id: str, file_path: str) -> int:
        pid = validate_project_id(project_id)
        existing = self._collection.get(
            where={"$and": [{"project_id": pid}, {"file_path": file_path}]},
            include=[],
        )
        ids = existing.get("ids") or []
        if ids:
            self._collection.delete(ids=ids)
        return len(ids)

    def list_project_chunks(self, project_id: str) -> list[RetrievalChunk]:
        pid = validate_project_id(project_id)
        existing = self._collection.get(
            where={"project_id": pid},
            include=["documents", "metadatas"],
        )
        ids = existing.get("ids") or []
        docs = existing.get("documents") or []
        metas = existing.get("metadatas") or []
        results: list[RetrievalChunk] = []
        for cid, doc, meta in zip(ids, docs, metas, strict=False):
            if meta.get("project_id") != pid:
                raise ProjectIsolationError("Cross-project leakage detected in project chunk scan.")
            results.append(
                RetrievalChunk(
                    chunk_id=cid,
                    project_id=pid,
                    document_id=str(meta.get("document_id", "")),
                    file_path=str(meta.get("file_path", "")),
                    language=str(meta.get("language", "unknown")),
                    line_start=int(meta.get("line_start", 1)),
                    line_end=int(meta.get("line_end", 1)),
                    content=str(doc),
                    score=0.0,
                    metadata=dict(meta),
                )
            )
        return results

    def health_check(self) -> tuple[bool, str]:
        try:
            self._client.heartbeat()
            return True, f"ChromaDB active ({self._mode})."
        except Exception as exc:
            return False, f"ChromaDB unavailable: {type(exc).__name__}: {exc}"


class InMemoryVectorStore(VectorStoreAdapter):
    """Explicit in-memory fallback/test vector store enforcing identical project isolation."""

    def __init__(self) -> None:
        self._records: dict[str, tuple[CodeChunk, list[float]]] = {}

    @property
    def store_name(self) -> str:
        return "in_memory_fallback"

    def upsert_chunks(self, project_id: str, chunks: list[CodeChunk], embeddings: list[list[float]]) -> int:
        pid = validate_project_id(project_id)
        for ch, vec in zip(chunks, embeddings, strict=True):
            if ch.project_id != pid:
                raise ProjectIsolationError("Cross-project chunk write rejected.")
            self._records[ch.chunk_id] = (ch, vec)
        return len(chunks)

    def query(
        self,
        project_id: str,
        query_embedding: list[float],
        top_k: int = 5,
        file_filter: str | None = None,
        language_filter: str | None = None,
        kind_filter: str | None = None,
    ) -> list[RetrievalChunk]:
        pid = validate_project_id(project_id)
        if top_k <= 0:
            return []
        scored: list[RetrievalChunk] = []
        for ch, vec in self._records.values():
            if ch.project_id != pid:
                continue
            if file_filter and ch.file_path != file_filter:
                continue
            if language_filter and ch.language != language_filter:
                continue
            if kind_filter and ch.kind != kind_filter:
                continue
            sim = _cosine(query_embedding, vec)
            scored.append(
                RetrievalChunk(
                    chunk_id=ch.chunk_id,
                    project_id=pid,
                    document_id=ch.document_id,
                    file_path=ch.file_path,
                    language=ch.language,
                    line_start=ch.line_start,
                    line_end=ch.line_end,
                    content=ch.content,
                    score=round(sim, 6),
                    metadata={
                        "project_id": pid,
                        "document_id": ch.document_id,
                        "file_path": ch.file_path,
                        "language": ch.language,
                        "kind": ch.kind,
                        "symbol_name": ch.symbol_name or "",
                        "line_start": ch.line_start,
                        "line_end": ch.line_end,
                        "content_hash": ch.content_hash,
                    },
                )
            )
        scored.sort(key=lambda item: item.score, reverse=True)
        return scored[:top_k]

    def delete_project(self, project_id: str) -> int:
        pid = validate_project_id(project_id)
        keys = [k for k, (ch, _) in self._records.items() if ch.project_id == pid]
        for k in keys:
            del self._records[k]
        return len(keys)

    def delete_file_chunks(self, project_id: str, file_path: str) -> int:
        pid = validate_project_id(project_id)
        keys = [
            k
            for k, (ch, _) in self._records.items()
            if ch.project_id == pid and ch.file_path == file_path
        ]
        for k in keys:
            del self._records[k]
        return len(keys)

    def list_project_chunks(self, project_id: str) -> list[RetrievalChunk]:
        pid = validate_project_id(project_id)
        return [
            RetrievalChunk(
                chunk_id=ch.chunk_id,
                project_id=pid,
                document_id=ch.document_id,
                file_path=ch.file_path,
                language=ch.language,
                line_start=ch.line_start,
                line_end=ch.line_end,
                content=ch.content,
                score=0.0,
                metadata={
                    "project_id": pid,
                    "document_id": ch.document_id,
                    "file_path": ch.file_path,
                    "language": ch.language,
                    "kind": ch.kind,
                    "symbol_name": ch.symbol_name or "",
                    "line_start": ch.line_start,
                    "line_end": ch.line_end,
                    "content_hash": ch.content_hash,
                },
            )
            for ch, _ in self._records.values()
            if ch.project_id == pid
        ]

    def health_check(self) -> tuple[bool, str]:
        return True, "In-memory fallback vector store active (ChromaDB not initialized)."


def _cosine(a: list[float], b: list[float]) -> float:
    if len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return max(0.0, dot / (na * nb))
