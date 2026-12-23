"""Incremental indexer computing changed/deleted files and updating vector storage."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from knowledge_engine.chunking.chunker import CodeChunk, chunk_loaded_file
from knowledge_engine.embeddings.providers import EmbeddingProvider
from knowledge_engine.ingestion.code_loader import load_code_file
from knowledge_engine.ingestion.document_loader import load_document_file
from knowledge_engine.ingestion.file_loader import LoadedFile, discover_project_files
from knowledge_engine.metadata.manifest import IndexManifestStore
from knowledge_engine.vector_store.chroma_store import VectorStoreAdapter
from shared.utilities import sha256_text, validate_project_id


@dataclass
class IndexRunOutput:
    indexed_files: int
    skipped_files: int
    total_chunks: int
    deleted_chunks: int
    documents_meta: list[dict[str, Any]]
    errors: list[str]


class ProjectIndexer:
    """Performs full or incremental project indexing into a single VectorStoreAdapter."""

    def __init__(
        self,
        *,
        embedder: EmbeddingProvider,
        vector_store: VectorStoreAdapter,
        manifest_store: IndexManifestStore | None = None,
    ) -> None:
        self.embedder = embedder
        self.vector_store = vector_store
        self.manifests = manifest_store or IndexManifestStore()

    def index(
        self, project_id: str, project_path: Path | str, *, incremental: bool = True
    ) -> IndexRunOutput:
        pid = validate_project_id(project_id)
        root = Path(project_path).resolve()
        candidates, skipped = discover_project_files(root)

        previous_manifest = self.manifests.load(pid) if incremental else {}
        next_manifest: dict[str, dict[str, str]] = {}
        current_rel_paths: set[str] = set()
        deleted_chunks = 0

        if not incremental:
            deleted_chunks += self.vector_store.delete_project(pid)

        docs_meta: list[dict[str, Any]] = []
        chunks_to_upsert: list[CodeChunk] = []
        indexed_files = 0
        errors: list[str] = []

        for path in candidates:
            loaded: LoadedFile | None = load_code_file(root, path) or load_document_file(root, path)
            if not loaded:
                skipped.append(f"Skipped loader filter: {path.relative_to(root).as_posix()}")
                continue

            current_rel_paths.add(loaded.relative_path)
            content_hash = sha256_text(loaded.content)
            doc_id = sha256_text(f"{pid}:{loaded.relative_path}")[:24]
            next_manifest[loaded.relative_path] = {
                "document_id": doc_id,
                "content_hash": content_hash,
            }

            if (
                incremental
                and loaded.relative_path in previous_manifest
                and previous_manifest[loaded.relative_path].get("content_hash") == content_hash
            ):
                continue

            if incremental and loaded.relative_path in previous_manifest:
                deleted_chunks += self.vector_store.delete_file_chunks(pid, loaded.relative_path)

            file_chunks = chunk_loaded_file(
                project_id=pid,
                document_id=doc_id,
                loaded=loaded,
            )
            if not file_chunks:
                continue

            indexed_files += 1
            chunks_to_upsert.extend(file_chunks)
            docs_meta.append(
                {
                    "document_id": doc_id,
                    "file_path": loaded.relative_path,
                    "document_type": loaded.kind,
                    "content_hash": content_hash,
                    "vector_store": self.vector_store.store_name,
                    "embedding_model": self.embedder.provider_name,
                    "chunks": [
                        {
                            "chunk_id": ch.chunk_id,
                            "line_start": ch.line_start,
                            "line_end": ch.line_end,
                        }
                        for ch in file_chunks
                    ],
                }
            )

        # Remove vectors for files deleted from workspace since last index
        if incremental:
            for old_path in set(previous_manifest.keys()) - current_rel_paths:
                deleted_chunks += self.vector_store.delete_file_chunks(pid, old_path)

        if chunks_to_upsert:
            embeddings = self.embedder.embed_texts([c.content for c in chunks_to_upsert])
            self.vector_store.upsert_chunks(pid, chunks_to_upsert, embeddings)

        self.manifests.save(pid, next_manifest)
        return IndexRunOutput(
            indexed_files=indexed_files,
            skipped_files=len(skipped),
            total_chunks=len(chunks_to_upsert),
            deleted_chunks=deleted_chunks,
            documents_meta=docs_meta,
            errors=errors,
        )

    def delete_index(self, project_id: str) -> int:
        pid = validate_project_id(project_id)
        deleted = self.vector_store.delete_project(pid)
        self.manifests.delete(pid)
        return deleted
