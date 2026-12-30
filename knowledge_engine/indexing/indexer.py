"""Incremental indexer computing changed/deleted files and updating vector storage."""

from __future__ import annotations

import logging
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

logger = logging.getLogger(__name__)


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
        if not root.exists() or not root.is_dir():
            msg = f"Project path does not exist or is not a directory: {project_path}"
            logger.error("Indexing aborted for project %s: %s", pid, msg)
            return IndexRunOutput(
                indexed_files=0,
                skipped_files=0,
                total_chunks=0,
                deleted_chunks=0,
                documents_meta=[],
                errors=[msg],
            )

        candidates, skipped = discover_project_files(root)

        previous_manifest = self.manifests.load(pid) if incremental else {}
        next_manifest: dict[str, dict[str, str]] = {}
        current_rel_paths: set[str] = set()
        deleted_chunks = 0

        docs_meta: list[dict[str, Any]] = []
        chunks_to_upsert: list[CodeChunk] = []
        modified_rel_paths: list[str] = []
        indexed_files = 0
        errors: list[str] = []

        for path in candidates:
            try:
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
                    modified_rel_paths.append(loaded.relative_path)

                file_chunks = chunk_loaded_file(
                    project_id=pid,
                    document_id=doc_id,
                    loaded=loaded,
                )
            except Exception as exc:
                rel = path.relative_to(root).as_posix()
                logger.warning("Failed to ingest '%s' for project %s: %s", rel, pid, exc)
                errors.append(f"{rel}: {type(exc).__name__}: {exc}")
                continue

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

        # Compute embeddings before mutating existing vectors so failed embeddings preserve prior state.
        embeddings: list[list[float]] = []
        if chunks_to_upsert:
            try:
                embeddings = self.embedder.embed_texts([c.content for c in chunks_to_upsert])
            except Exception as exc:
                logger.exception("Failed to generate embeddings for project %s", pid)
                errors.append(f"Embedding failed: {type(exc).__name__}: {exc}")
                return IndexRunOutput(
                    indexed_files=0,
                    skipped_files=len(skipped),
                    total_chunks=0,
                    deleted_chunks=0,
                    documents_meta=[],
                    errors=errors,
                )

        if not incremental:
            deleted_chunks += self.vector_store.delete_project(pid)
        else:
            for mod_path in modified_rel_paths:
                deleted_chunks += self.vector_store.delete_file_chunks(pid, mod_path)
            for old_path in set(previous_manifest.keys()) - current_rel_paths:
                deleted_chunks += self.vector_store.delete_file_chunks(pid, old_path)

        if chunks_to_upsert:
            try:
                self.vector_store.upsert_chunks(pid, chunks_to_upsert, embeddings)
            except Exception as exc:
                logger.exception("Failed to upsert chunks for project %s", pid)
                errors.append(f"Vector upsert failed: {type(exc).__name__}: {exc}")
                return IndexRunOutput(
                    indexed_files=0,
                    skipped_files=len(skipped),
                    total_chunks=0,
                    deleted_chunks=deleted_chunks,
                    documents_meta=[],
                    errors=errors,
                )

        self.manifests.save(pid, next_manifest)
        logger.info(
            "Indexed project %s (incremental=%s): indexed_files=%d, total_chunks=%d, deleted_chunks=%d, errors=%d",
            pid,
            incremental,
            indexed_files,
            len(chunks_to_upsert),
            deleted_chunks,
            len(errors),
        )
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
