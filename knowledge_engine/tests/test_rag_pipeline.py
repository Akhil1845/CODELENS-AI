"""Tests for RAG Knowledge Engine: chunking, secret redaction, isolation, and incremental indexing."""

from pathlib import Path

from knowledge_engine.embeddings.providers import HashingFallbackEmbeddingProvider
from knowledge_engine.service import KnowledgeService
from knowledge_engine.vector_store.chroma_store import ChromaVectorStore, InMemoryVectorStore


def _make_service(tmp_path: Path) -> KnowledgeService:
    embedder = HashingFallbackEmbeddingProvider()
    try:
        store = ChromaVectorStore(persist_dir=tmp_path / "chroma")
    except Exception:
        store = InMemoryVectorStore()
    return KnowledgeService(
        embedder=embedder,
        vector_store=store,
        manifest_dir=tmp_path / "manifests",
    )


def test_rag_ingest_isolation_redaction_and_incremental_reindex(tmp_path: Path) -> None:
    proj_a = tmp_path / "proj_a"
    proj_b = tmp_path / "proj_b"
    proj_a.mkdir()
    proj_b.mkdir()

    (proj_a / "billing.py").write_text(
        'API_KEY = "sk-1234567890abcdefghijklmnop"\n'
        "def compute_invoice_total(amount: float) -> float:\n"
        '    """Compute total invoice amount including tax."""\n'
        "    return round(amount * 1.18, 2)\n",
        encoding="utf-8",
    )
    (proj_b / "auth_service.py").write_text(
        "def verify_quantum_token(token: str) -> bool:\n"
        '    """Unique Project B token verifier."""\n'
        "    return token.startswith('qtk_')\n",
        encoding="utf-8",
    )

    service = _make_service(tmp_path)
    sum_a = service.ingest_project("proj_alpha_1", proj_a)
    sum_b = service.ingest_project("proj_beta_2", proj_b)
    assert sum_a.indexed_files == 1
    assert sum_b.indexed_files == 1
    assert sum_a.total_chunks >= 1

    # Query Project A: must find billing.py, MUST NOT leak Project B chunks, MUST redact secret!
    res_a = service.retrieve_context("proj_alpha_1", "compute_invoice_total", top_k=5)
    assert len(res_a.chunks) >= 1
    assert all(ch.project_id == "proj_alpha_1" for ch in res_a.chunks)
    assert all("verify_quantum_token" not in ch.content for ch in res_a.chunks)
    assert all("sk-1234567890" not in ch.content for ch in res_a.chunks)
    assert res_a.citations[0].file_path == "billing.py"
    assert res_a.citations[0].line_start >= 1

    # Incremental second run with zero edits should index 0 files
    sum_a_inc = service.ingest_project("proj_alpha_1", proj_a)
    assert sum_a_inc.indexed_files == 0

    # Delete Project A index
    deleted = service.delete_project_index("proj_alpha_1")
    assert deleted >= 1
    after_del = service.retrieve_context("proj_alpha_1", "compute_invoice_total", top_k=5)
    assert after_del.chunks == []

    # Reindex Project A
    reindexed = service.reindex_project("proj_alpha_1", proj_a)
    assert reindexed.indexed_files == 1
