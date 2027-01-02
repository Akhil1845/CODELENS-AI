"""RAG pipeline discovery checking genuine embedding, vector store, and retrieval wiring."""

from __future__ import annotations

import re

from intelligence.detectors.pattern_matcher import _matchable_lines
from intelligence.evidence.collector import (
    format_evidence_source,
    make_line_evidence,
    normalize_line_number,
)
from intelligence.repository.scanner import ScannedFile
from intelligence.scanners.manifest_parser import DeclaredDependency
from shared.enums import EvidenceStatus
from shared.schemas import EvidenceItem, TechnologyMatch

_EMBEDDING_RE = re.compile(r"\bembed_texts\(|SentenceTransformer\(|\bOllamaEmbeddings\(|/api/embeddings")
_VECTOR_RE = re.compile(r"chromadb\.(?:Persistent|Http)Client|get_or_create_collection|pgvector|VectorStore")
_RETRIEVAL_RE = re.compile(r"\bretrieve_context\(|\.similarity_search\(|\.query\(")
_RAG_EXTS: frozenset[str] = frozenset(
    {".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts"}
)


def detect_rag_components(
    files: list[ScannedFile], deps: list[DeclaredDependency]
) -> list[TechnologyMatch]:
    """Confirm RAG pipeline only when embedding/vector/retrieval primitives exist in source."""
    embed_ev: list[EvidenceItem] = []
    vector_ev: list[EvidenceItem] = []
    retrieval_ev: list[EvidenceItem] = []

    for f in files:
        if f.extension.lower() not in _RAG_EXTS:
            continue
        raw_lines, matchable_lines = _matchable_lines(f)
        for line_no, (raw_line, line) in enumerate(zip(raw_lines, matchable_lines, strict=False), start=1):
            if not line.strip():
                continue
            if _EMBEDDING_RE.search(line) and len(embed_ev) < 3:
                embed_ev.append(make_line_evidence(f, line_number=line_no, snippet=raw_line, collector="rag_detector"))
            if _VECTOR_RE.search(line) and len(vector_ev) < 3:
                vector_ev.append(make_line_evidence(f, line_number=line_no, snippet=raw_line, collector="rag_detector"))
            if _RETRIEVAL_RE.search(line) and len(retrieval_ev) < 3:
                retrieval_ev.append(make_line_evidence(f, line_number=line_no, snippet=raw_line, collector="rag_detector"))

    matches: list[TechnologyMatch] = []
    if embed_ev and vector_ev and retrieval_ev:
        matches.append(
            TechnologyMatch(
                name="End-to-End RAG Pipeline",
                category="rag",
                status=EvidenceStatus.SOURCE_CONFIRMED,
                evidence=embed_ev[:1] + vector_ev[:1] + retrieval_ev[:1],
                notes="Confirmed embedding, vector store, and retrieval stages in source.",
            )
        )
    elif vector_ev or embed_ev:
        matches.append(
            TechnologyMatch(
                name="Partial RAG Primitives",
                category="rag",
                status=EvidenceStatus.INFERRED,
                evidence=embed_ev[:2] + vector_ev[:2],
                notes="Partial embedding or vector store code found without full retrieval loop.",
            )
        )
    else:
        rag_deps = [
            d
            for d in deps
            if (d.normalized_name or d.name.lower())
            in {"chromadb", "pgvector", "sentence-transformers", "faiss-cpu"}
        ]
        if rag_deps:
            primary_dep = rag_deps[0]
            dep_line_no = normalize_line_number(primary_dep.line_number)
            matches.append(
                TechnologyMatch(
                    name=primary_dep.name,
                    category="rag",
                    status=EvidenceStatus.CONFIGURATION_CONFIRMED,
                    evidence=[
                        EvidenceItem(
                            source=format_evidence_source(primary_dep.manifest_file, dep_line_no),
                            file_path=primary_dep.manifest_file,
                            line_start=dep_line_no,
                            line_end=dep_line_no,
                            status=EvidenceStatus.CONFIGURATION_CONFIRMED,
                            confidence=0.8,
                            collector="rag_detector",
                            details={
                                "ecosystem": primary_dep.ecosystem,
                                "normalized_name": primary_dep.normalized_name,
                            },
                        )
                    ],
                    notes="Vector/embedding package declared in manifest without confirmed pipeline code.",
                )
            )
    return matches
