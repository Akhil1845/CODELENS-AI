"""Tests for RAG Knowledge Engine: chunking, secret redaction, isolation, and incremental indexing."""

from pathlib import Path

import pytest

from knowledge_engine.embeddings.providers import HashingFallbackEmbeddingProvider
from knowledge_engine.service import KnowledgeService
from knowledge_engine.vector_store.chroma_store import ChromaVectorStore, InMemoryVectorStore
from shared.enums import EvidenceStatus
from shared.exceptions import ValidationError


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
        memory_dir=tmp_path / "memory",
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


def test_rag_empty_query_invalid_project_and_missing_path(tmp_path: Path) -> None:
    service = _make_service(tmp_path)

    with pytest.raises(ValidationError):
        service.ingest_project("bad project id!", tmp_path)

    with pytest.raises(ValidationError):
        service.retrieve_context("../escape", "anything")

    empty_res = service.retrieve_context("proj_alpha_1", "   ")
    assert empty_res.chunks == []
    assert empty_res.citations == []
    assert empty_res.status == EvidenceStatus.NOT_DETECTED
    assert empty_res.warnings

    missing = service.ingest_project("proj_missing_1", tmp_path / "does_not_exist")
    assert missing.indexed_files == 0
    assert len(missing.errors) == 1


def test_rag_metadata_filtering_persistence_and_memory(tmp_path: Path) -> None:
    proj = tmp_path / "proj_docs"
    proj.mkdir()
    (proj / "GUIDE.md").write_text(
        "# Architecture Overview\n\n"
        "CodeLens AI uses ChromaDB for isolated project retrieval.\n",
        encoding="utf-8",
    )
    (proj / "service.py").write_text(
        "def run_chromadb_lookup() -> str:\n"
        '    """Run isolated ChromaDB retrieval lookup."""\n'
        '    return "ok"\n',
        encoding="utf-8",
    )
    (proj / ".env").write_text("SECRET_KEY=super_secret_do_not_index\n", encoding="utf-8")

    service_1 = _make_service(tmp_path)
    summary = service_1.ingest_project("proj_persist_1", proj)
    assert summary.indexed_files == 2

    # Language and kind filtering
    py_only = service_1.retrieve_context(
        "proj_persist_1", "ChromaDB retrieval", top_k=5, language_filter="python"
    )
    assert py_only.chunks
    assert all(ch.language == "python" for ch in py_only.chunks)
    assert all(ch.file_path == "service.py" for ch in py_only.chunks)

    doc_only = service_1.retrieve_context(
        "proj_persist_1", "ChromaDB retrieval", top_k=5, kind_filter="document"
    )
    assert doc_only.chunks
    assert all(ch.file_path == "GUIDE.md" for ch in doc_only.chunks)

    # .env must never be indexed
    env_check = service_1.retrieve_context("proj_persist_1", "super_secret_do_not_index", top_k=5)
    assert all(".env" not in ch.file_path for ch in env_check.chunks)

    # Persistence across a fresh KnowledgeService instance (vectors + memory)
    service_2 = _make_service(tmp_path)
    persisted_hits = service_2.retrieve_context("proj_persist_1", "run_chromadb_lookup", top_k=3)
    assert persisted_hits.chunks
    assert persisted_hits.citations[0].file_path == "service.py"
    recent_mem = service_2.pipeline.memory.get_recent("proj_persist_1")
    assert len(recent_mem) >= 4
    assert recent_mem[-1]["query"] == "run_chromadb_lookup"

    # Incremental update on file modification and deletion
    (proj / "service.py").write_text(
        "def run_chromadb_lookup_v2() -> str:\n"
        '    """Updated ChromaDB lookup."""\n'
        '    return "v2"\n',
        encoding="utf-8",
    )
    (proj / "GUIDE.md").unlink()
    inc = service_2.ingest_project("proj_persist_1", proj)
    assert inc.indexed_files == 1
    assert inc.deleted_chunks >= 2

    deleted_res = service_2.retrieve_context("proj_persist_1", "Architecture Overview", top_k=5)
    assert all(ch.file_path != "GUIDE.md" for ch in deleted_res.chunks)


def test_rag_resilience_atomic_indexing_and_dimension_isolation(tmp_path: Path) -> None:
    proj = tmp_path / "proj_resilience"
    proj.mkdir()
    (proj / "alpha.py").write_text(
        "def alpha_handler() -> str:\n"
        '    """Original alpha handler."""\n'
        '    return "alpha"\n',
        encoding="utf-8",
    )

    service = _make_service(tmp_path)
    first = service.ingest_project("proj_atomic_1", proj)
    assert first.indexed_files == 1

    # Secret in query must be redacted before persisting in project memory
    service.retrieve_context("proj_atomic_1", "alpha_handler sk-1234567890abcdefghijklmnop")
    mem = service.pipeline.memory.get_recent("proj_atomic_1")
    assert all("sk-1234567890" not in str(entry["query"]) for entry in mem)

    # Corrupted manifest and memory files must not crash
    (tmp_path / "manifests" / "proj_atomic_1.json").write_text("{bad json", encoding="utf-8")
    (tmp_path / "memory" / "proj_atomic_1.json").write_text("{bad json", encoding="utf-8")
    service_corrupt = _make_service(tmp_path)
    assert service_corrupt.pipeline.memory.get_recent("proj_atomic_1") == []

    # Re-establish clean index, then simulate embedding failure on modified file
    service_corrupt.reindex_project("proj_atomic_1", proj)
    (proj / "alpha.py").write_text(
        "def alpha_handler_v2() -> str:\n"
        '    """Modified alpha handler."""\n'
        '    return "v2"\n',
        encoding="utf-8",
    )

    class _FailingEmbedder(HashingFallbackEmbeddingProvider):
        def embed_texts(self, texts: list[str]) -> list[list[float]]:
            raise RuntimeError("Simulated embedding outage")

    failing_service = KnowledgeService(
        embedder=_FailingEmbedder(),
        vector_store=service_corrupt.vector_store,
        manifest_dir=tmp_path / "manifests",
        memory_dir=tmp_path / "memory",
    )
    failed_run = failing_service.ingest_project("proj_atomic_1", proj)
    assert failed_run.indexed_files == 0
    assert any("Simulated embedding outage" in err for err in failed_run.errors)

    # Original chunks must still be intact after failed embedding
    intact = service_corrupt.retrieve_context("proj_atomic_1", "Original alpha handler", top_k=3)
    assert intact.chunks
    assert "alpha_handler" in intact.chunks[0].content

    # Switching embedding dimensions uses a separate collection instead of raising InvalidDimensionException
    try:
        store_d384 = ChromaVectorStore(persist_dir=tmp_path / "chroma", embedding_dimension=384)
    except Exception:
        store_d384 = InMemoryVectorStore()
    service_d384 = KnowledgeService(
        embedder=HashingFallbackEmbeddingProvider(dimension=384),
        vector_store=store_d384,
        manifest_dir=tmp_path / "manifests_d384",
        memory_dir=tmp_path / "memory_d384",
    )
    d384_sum = service_d384.ingest_project("proj_atomic_1", proj)
    assert d384_sum.indexed_files == 1
    d384_hits = service_d384.retrieve_context("proj_atomic_1", "alpha_handler_v2", top_k=3)
    assert d384_hits.chunks


def test_rag_pdf_and_docx_ingestion(tmp_path: Path) -> None:
    from docx import Document
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    proj = tmp_path / "proj_office_docs"
    proj.mkdir()

    # Build a minimal valid 1-page PDF with extractable text + secret
    pdf_path = proj / "architecture.pdf"
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    font_ref = writer._add_object(font)
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_ref})}
    )
    stream = DecodedStreamObject()
    stream.set_data(
        b"BT /F1 12 Tf 72 720 Td (CodeLens PDF Vector Store Guide sk-1234567890abcdefghijklmnop) Tj ET"
    )
    stream_ref = writer._add_object(stream)
    page[NameObject("/Contents")] = stream_ref
    with pdf_path.open("wb") as f:
        writer.write(f)

    # Build a real DOCX with paragraphs, table, and secret
    docx_path = proj / "design_spec.docx"
    doc = Document()
    doc.add_paragraph("CodeLens DOCX Specification for ChromaDB Retrieval.")
    table = doc.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text = "Component"
    table.rows[0].cells[1].text = "KnowledgeService secret=sk-ant-1234567890abcdefghij"
    doc.save(str(docx_path))

    service = _make_service(tmp_path)
    summary = service.ingest_project("proj_docs_1", proj)
    assert summary.indexed_files == 2
    assert summary.total_chunks >= 2

    pdf_res = service.retrieve_context("proj_docs_1", "PDF Vector Store Guide", top_k=5)
    assert pdf_res.chunks
    assert any(ch.file_path == "architecture.pdf" for ch in pdf_res.chunks)
    assert all("sk-1234567890" not in ch.content for ch in pdf_res.chunks)
    assert any(c.file_path == "architecture.pdf" and c.line_start >= 1 for c in pdf_res.citations)

    docx_res = service.retrieve_context("proj_docs_1", "DOCX Specification ChromaDB", top_k=5)
    assert docx_res.chunks
    assert any(ch.file_path == "design_spec.docx" for ch in docx_res.chunks)
    assert all("sk-ant-1234567890" not in ch.content for ch in docx_res.chunks)
