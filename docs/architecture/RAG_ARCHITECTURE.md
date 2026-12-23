# RAG Knowledge Engine Architecture

`knowledge_engine/` provides the single shared retrieval-augmented generation pipeline for CodeLens AI.

```mermaid
flowchart TD
    Files["Project Workspace (storage/projects/proj_xxx)"] --> Loader["file_loader / code_loader / document_loader"]
    Loader --> Redact["Secret Redaction (shared/utilities/redact_secrets)"]
    Redact --> Parser["Code & Document Parser (Python AST / Brace / Markdown)"]
    Parser --> Chunker["Code-Aware Chunker (file_path, line_start, line_end)"]
    Chunker --> Manifest["SHA-256 Incremental Manifest"]
    Manifest --> Embed["EmbeddingProvider (SentenceTransformers / Ollama / Fallback)"]
    Embed --> VectorDB["ChromaVectorStore (project_id metadata isolation)"]
    Query["User / Agent Query"] --> Hybrid["HybridRetriever (Vector + Lexical)"]
    VectorDB --> Hybrid
    Hybrid --> Rerank["HybridReranker"]
    Rerank --> Cite["Citation Builder + Untrusted Data Wrapper"]
    Cite --> Consumer["Backend Chat / Specialist Agents"]
```

## Guarantees

1. **Project Isolation**: All queries enforce `where={"project_id": project_id}` and verify returned metadata against `project_id`, raising `ProjectIsolationError` on mismatch.
2. **Incremental Indexing**: Unchanged files matching their SHA-256 hash are skipped; changed or deleted files purge stale chunks automatically.
3. **Prompt Injection Defense**: Retrieved snippets are wrapped with `UNTRUSTED_DATA_BEGIN` / `UNTRUSTED_DATA_END` delimiters so LLMs treat repository contents as data rather than instructions.
4. **Public Service Methods**: `ingest_project`, `retrieve_context`, `delete_project_index`, and `reindex_project`.
