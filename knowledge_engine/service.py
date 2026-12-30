"""Shared RAG service consumed by FastAPI endpoints and all LangGraph agents."""

from __future__ import annotations

import logging
from functools import lru_cache
from pathlib import Path
from typing import Any

from backend.app.core.config import get_settings
from knowledge_engine.embeddings.providers import EmbeddingProvider, resolve_embedding_provider
from knowledge_engine.metadata.manifest import IndexManifestStore
from knowledge_engine.pipeline import RagPipeline
from knowledge_engine.vector_store.chroma_store import (
    ChromaVectorStore,
    InMemoryVectorStore,
    VectorStoreAdapter,
)
from shared.schemas import IndexingSummary, RetrievalResponse

logger = logging.getLogger(__name__)


class KnowledgeService:
    """Facade implementing KnowledgeServiceProtocol over RagPipeline."""

    def __init__(
        self,
        *,
        embedder: EmbeddingProvider | None = None,
        vector_store: VectorStoreAdapter | None = None,
        manifest_dir: Path | str | None = None,
        memory_dir: Path | str | None = None,
    ) -> None:
        settings = get_settings()
        self.embedder = embedder or resolve_embedding_provider(
            preferred=settings.embedding_provider,
            model_name=settings.embedding_model_name,
            ollama_base_url=settings.ollama_base_url,
        )
        if vector_store is not None:
            self.vector_store = vector_store
        else:
            embedding_dim = getattr(self.embedder, "dimension", None)
            try:
                self.vector_store = ChromaVectorStore(
                    persist_dir=settings.chroma_persist_dir,
                    host=settings.chroma_host,
                    port=settings.chroma_port,
                    embedding_dimension=embedding_dim if isinstance(embedding_dim, int) else None,
                )
            except Exception as exc:
                logger.warning(
                    "ChromaVectorStore initialization failed (%s); falling back to InMemoryVectorStore.",
                    exc,
                )
                self.vector_store = InMemoryVectorStore()

        manifest_store = IndexManifestStore(
            manifest_dir or (settings.chroma_persist_dir / "manifests")
        )
        resolved_memory_dir = memory_dir or (settings.chroma_persist_dir / "memory")
        self.pipeline = RagPipeline(
            embedder=self.embedder,
            vector_store=self.vector_store,
            manifest_store=manifest_store,
            memory_dir=resolved_memory_dir,
        )

    def ingest_project(self, project_id: str, project_path: Path | str) -> IndexingSummary:
        summary, _ = self.pipeline.ingest_project(project_id, project_path, incremental=True)
        return summary

    def ingest_project_with_metadata(
        self, project_id: str, project_path: Path | str
    ) -> tuple[IndexingSummary, list[dict[str, Any]]]:
        return self.pipeline.ingest_project(project_id, project_path, incremental=True)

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
        return self.pipeline.retrieve_context(
            project_id,
            query,
            top_k=top_k,
            use_reranker=use_reranker,
            file_filter=file_filter,
            language_filter=language_filter,
            kind_filter=kind_filter,
        )

    def delete_project_index(self, project_id: str) -> int:
        return self.pipeline.delete_project_index(project_id)

    def reindex_project(
        self, project_id: str, project_path: Path | str | None = None
    ) -> IndexingSummary:
        summary, _ = self.pipeline.reindex_project(project_id, project_path)
        return summary

    def reindex_project_with_metadata(
        self, project_id: str, project_path: Path | str | None = None
    ) -> tuple[IndexingSummary, list[dict[str, Any]]]:
        return self.pipeline.reindex_project(project_id, project_path)

    def check_health(self) -> tuple[bool, str]:
        return self.vector_store.health_check()


@lru_cache(maxsize=1)
def get_knowledge_service() -> KnowledgeService:
    """Return cached singleton KnowledgeService shared by backend and agents."""
    return KnowledgeService()
