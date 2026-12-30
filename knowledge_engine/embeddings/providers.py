"""Embedding provider abstraction for RAG ingestion and query vectorization."""

from __future__ import annotations

import hashlib
import logging
import math
import re
from abc import ABC, abstractmethod

import httpx

logger = logging.getLogger(__name__)


class EmbeddingProvider(ABC):
    """Abstract interface for text/code embedding generation."""

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Identifier describing the provider and model."""

    @abstractmethod
    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """Embed a batch of strings into float vectors."""

    def embed_query(self, query: str) -> list[float]:
        """Embed a single retrieval query."""
        return self.embed_texts([query])[0]


class OllamaEmbeddingProvider(EmbeddingProvider):
    """Calls local Ollama /api/embeddings endpoint."""

    def __init__(self, base_url: str = "http://localhost:11434", model: str = "nomic-embed-text") -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model

    @property
    def provider_name(self) -> str:
        return f"ollama:{self.model}"

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        with httpx.Client(timeout=10.0) as client:
            for text in texts:
                resp = client.post(
                    f"{self.base_url}/api/embeddings",
                    json={"model": self.model, "prompt": text},
                )
                resp.raise_for_status()
                vectors.append(list(resp.json()["embedding"]))
        return vectors


class SentenceTransformerEmbeddingProvider(EmbeddingProvider):
    """Uses local sentence-transformers model when installed and cached."""

    def __init__(self, model_name: str = "all-MiniLM-L6-v2") -> None:
        self.model_name = model_name
        self._model = None

    @property
    def provider_name(self) -> str:
        return f"sentence_transformers:{self.model_name}"

    def _load(self):
        if self._model is None:
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(self.model_name, local_files_only=True)
        return self._model

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        model = self._load()
        embeddings = model.encode(texts, normalize_embeddings=True)
        return [vec.tolist() for vec in embeddings]


class HashingFallbackEmbeddingProvider(EmbeddingProvider):
    """Deterministic feature-hashing embedding adapter used when neural models are unavailable/offline."""

    def __init__(self, dimension: int = 256) -> None:
        self.dimension = dimension

    @property
    def provider_name(self) -> str:
        return f"feature_hash_{self.dimension}d"

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        return [self._embed_one(text) for text in texts]

    def _embed_one(self, text: str) -> list[float]:
        vec = [0.0] * self.dimension
        tokens = re.findall(r"[A-Za-z_][A-Za-z0-9_]*|\d+", text.lower())
        for tok in tokens:
            digest = hashlib.blake2b(tok.encode("utf-8"), digest_size=8).digest()
            idx = int.from_bytes(digest[:4], "big") % self.dimension
            sign = 1.0 if (digest[4] & 1) == 0 else -1.0
            vec[idx] += sign
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]


def resolve_embedding_provider(
    preferred: str = "sentence_transformers",
    model_name: str = "all-MiniLM-L6-v2",
    ollama_base_url: str = "http://localhost:11434",
) -> EmbeddingProvider:
    """Resolve an active embedding provider without failing offline environments."""
    if preferred == "ollama":
        provider = OllamaEmbeddingProvider(base_url=ollama_base_url, model=model_name)
        try:
            provider.embed_query("healthcheck")
            return provider
        except Exception as exc:
            logger.warning(
                "Ollama embedding provider unavailable (%s); falling back to deterministic feature-hash embeddings.",
                exc,
            )
            return HashingFallbackEmbeddingProvider()

    if preferred == "sentence_transformers":
        st_provider = SentenceTransformerEmbeddingProvider(model_name=model_name)
        try:
            st_provider._load()
            return st_provider
        except Exception as exc:
            logger.warning(
                "SentenceTransformer embedding provider unavailable (%s); falling back to deterministic feature-hash embeddings.",
                exc,
            )
            return HashingFallbackEmbeddingProvider()

    return HashingFallbackEmbeddingProvider()
