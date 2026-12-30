"""Reusable RAG pipeline orchestrating ingestion, chunking, indexing, retrieval, and citations."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from knowledge_engine.citations.builder import build_citations
from knowledge_engine.embeddings.providers import EmbeddingProvider
from knowledge_engine.indexing.indexer import ProjectIndexer
from knowledge_engine.memory.project_memory import ProjectMemoryStore
from knowledge_engine.metadata.manifest import IndexManifestStore
from knowledge_engine.reranking.reranker import HybridReranker
from knowledge_engine.retrieval.retriever import HybridRetriever
from knowledge_engine.vector_store.chroma_store import VectorStoreAdapter
from shared.enums import EvidenceStatus
from shared.schemas import IndexingSummary, RetrievalResponse
from shared.utilities import validate_project_id, wrap_untrusted_content


class RagPipeline:
    """End-to-end project-isolated RAG pipeline."""

    def __init__(
        self,
        *,
        embedder: EmbeddingProvider,
        vector_store: VectorStoreAdapter,
        manifest_store: IndexManifestStore | None = None,
        memory_dir: Path | str | None = None,
    ) -> None:
        self.embedder = embedder
        self.vector_store = vector_store
        self.manifests = manifest_store or IndexManifestStore()
        self.indexer = ProjectIndexer(
            embedder=self.embedder,
            vector_store=self.vector_store,
            manifest_store=self.manifests,
        )
        self.retriever = HybridRetriever(embedder=self.embedder, vector_store=self.vector_store)
        self.reranker = HybridReranker()
        self.memory = ProjectMemoryStore(memory_dir=memory_dir)
        self._project_paths: dict[str, Path] = {}

    def ingest_project(
        self, project_id: str, project_path: Path | str, *, incremental: bool = True
    ) -> tuple[IndexingSummary, list[dict[str, Any]]]:
        pid = validate_project_id(project_id)
        resolved = Path(project_path).resolve()
        self._project_paths[pid] = resolved
        run = self.indexer.index(pid, resolved, incremental=incremental)
        summary = IndexingSummary(
            project_id=pid,
            indexed_files=run.indexed_files,
            skipped_files=run.skipped_files,
            total_chunks=run.total_chunks,
            deleted_chunks=run.deleted_chunks,
            embedding_provider=self.embedder.provider_name,
            vector_store=self.vector_store.store_name,
            errors=run.errors,
        )
        return summary, run.documents_meta

    def retrieve_context(
        self,
        project_id: str,
        query: str,
        top_k: int = 5,
        *,
        use_reranker: bool = True,
        file_filter: str | None = None,
        language_filter: str | None = None,
        kind_filter: str | None = None,
    ) -> RetrievalResponse:
        pid = validate_project_id(project_id)
        if not query or not query.strip():
            return RetrievalResponse(
                project_id=pid,
                query=query,
                chunks=[],
                citations=[],
                context_text="",
                retrieval_mode="hybrid_reranked" if use_reranker else "hybrid",
                status=EvidenceStatus.NOT_DETECTED,
                warnings=["Empty query provided; returning no results."],
            )
        raw_hits = self.retriever.retrieve(
            pid,
            query,
            top_k=max(top_k * 2, top_k),
            file_filter=file_filter,
            language_filter=language_filter,
            kind_filter=kind_filter,
        )
        chunks = (
            self.reranker.rerank(query, raw_hits, top_k=top_k)
            if use_reranker
            else raw_hits[:top_k]
        )
        citations = build_citations(chunks)
        self.memory.record_query(pid, query, [c.file_path for c in citations])

        context_sections = [
            wrap_untrusted_content(
                f"{ch.file_path}:L{ch.line_start}-L{ch.line_end}",
                ch.content,
            )
            for ch in chunks
        ]
        warnings: list[str] = []
        if self.vector_store.store_name != "chromadb":
            warnings.append(
                f"Using '{self.vector_store.store_name}' fallback store because ChromaDB was unavailable."
            )
        if self.embedder.provider_name.startswith("feature_hash"):
            warnings.append(
                "Using deterministic feature-hash fallback embeddings (SentenceTransformers/Ollama unavailable)."
            )

        status = EvidenceStatus.SOURCE_CONFIRMED if chunks else EvidenceStatus.NOT_DETECTED
        return RetrievalResponse(
            project_id=pid,
            query=query,
            chunks=chunks,
            citations=citations,
            context_text="\n\n".join(context_sections),
            retrieval_mode="hybrid_reranked" if use_reranker else "hybrid",
            status=status,
            warnings=warnings,
        )

    def delete_project_index(self, project_id: str) -> int:
        pid = validate_project_id(project_id)
        self.memory.clear_project(pid)
        return self.indexer.delete_index(pid)

    def reindex_project(
        self, project_id: str, project_path: Path | str | None = None
    ) -> tuple[IndexingSummary, list[dict[str, Any]]]:
        pid = validate_project_id(project_id)
        path = Path(project_path).resolve() if project_path else self._project_paths.get(pid)
        if path is None:
            path = Path("./storage/projects").resolve() / pid
        return self.ingest_project(pid, path, incremental=False)
