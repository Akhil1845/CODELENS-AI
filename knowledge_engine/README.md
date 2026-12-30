# RAG and Knowledge Engine (`knowledge_engine/`)

**Owner:** Member 5 — RAG and Knowledge Engine

## Architecture

`knowledge_engine/` provides the single shared RAG pipeline consumed by FastAPI endpoints (`/api/v1/knowledge/*`, `/api/v1/chat/*`) and LangGraph specialist agents (`agent_engine/`) via `KnowledgeService` ([`service.py`](service.py)), implementing `KnowledgeServiceProtocol` in [`shared/contracts/module_interfaces.py`](../shared/contracts/module_interfaces.py).

```text
Project Files ──▶ ingestion/ (discovery + secret redaction)
                      │
                      ▼
                 parsing/ + chunking/ (AST/heading spans + line numbers)
                      │
                      ▼
                 indexing/ + metadata/ (SHA-256 incremental manifest)
                      │
                      ▼
                 embeddings/ ──▶ vector_store/ (ChromaDB, project_id isolated)
                                      │
Query ──▶ retrieval/ (hybrid vector + lexical + metadata filters)
              │
              ▼
         reranking/ ──▶ citations/ + memory/ ──▶ RetrievalResponse
```

No module may create a second independent RAG pipeline.

## Ingestion Workflow

- **File Discovery (`ingestion/file_loader.py`):** Walks `project_path` safely (`safe_resolve_path`), skips ignored directories (`IGNORED_DIRECTORIES`), symlinks, empty files, unsupported extensions, and files exceeding `DEFAULT_MAX_INDEX_FILE_BYTES`.
- **Code & Document Loaders (`ingestion/code_loader.py`, `ingestion/document_loader.py`):** Reads UTF-8 text files, `.pdf` files via `pypdf` (`[Page N]` markers), and `.docx` files via `python-docx` (paragraphs and tables), applying `redact_secrets()` before parsing or chunking. `.env` and `.env.<env>` files (except `.env.example`) are skipped completely.
- **Incremental Indexing (`indexing/indexer.py`, `metadata/manifest.py`):** Computes SHA-256 content hashes per file and persists them under `storage/chroma/manifests/<project_id>.json`. Unchanged files are skipped, embeddings for new/modified files are computed before deleting stale vectors (so failed embeddings preserve prior vectors and manifests), and deleted files have their vectors removed. Missing `project_path` or corrupted manifest files are handled safely without crashing.

## Chunking and Embedding

- **Code-Aware Parsing (`parsing/parser.py`):** Uses Python `ast` for functions/classes, regex symbol boundaries for JS/TS/Java, and heading boundaries for Markdown, falling back to module-level spans for other formats.
- **Line-Preserving Chunking (`chunking/chunker.py`):** Splits segments into bounded windows (`max_lines=80`, `overlap_lines=10`) while preserving `file_path`, `language`, `kind`, `symbol_name`, `line_start`, `line_end`, and `content_hash`.
- **Embedding Providers (`embeddings/providers.py`):** `resolve_embedding_provider()` supports:
  1. `sentence_transformers` (`SentenceTransformerEmbeddingProvider`, `local_files_only=True`)
  2. `ollama` (`OllamaEmbeddingProvider` calling `/api/embeddings`)
  3. `HashingFallbackEmbeddingProvider` (`feature_hash_256d`) as an offline/deterministic fallback when neural models or Ollama are unavailable, logged with a warning.

## Vector Storage

- **Primary Store (`vector_store/chroma_store.py`):** `ChromaVectorStore` uses `chromadb.PersistentClient` (default `./storage/chroma`) or `chromadb.HttpClient` when `CHROMA_HOST` is set. When `embedding_dimension` is provided by `KnowledgeService`, collections are scoped as `codelens_project_chunks_d<dim>` so switching embedding providers never triggers dimension-mismatch errors.
- **Project Isolation:** All upserts, queries, scans, and deletions validate `project_id` (`validate_project_id`) and enforce `{"project_id": project_id}` metadata filters; cross-project mismatches raise `ProjectIsolationError`.
- **Batching & Fallback:** Upserts are batched in slices of 500 chunks. If ChromaDB initialization fails, `KnowledgeService` logs a warning and falls back to `InMemoryVectorStore`.

## Retrieval and Reranking

- **Hybrid Retrieval (`retrieval/retriever.py`):** `HybridRetriever` combines cosine vector similarity with lexical token overlap across project chunks, supporting `file_filter`, `language_filter`, and `kind_filter`. Empty/whitespace queries and non-positive `top_k` return empty results safely.
- **Reranking (`reranking/reranker.py`):** `HybridReranker` boosts exact phrase matches and query-term matches in `file_path` and `symbol_name`, returning the top `top_k` `RetrievalChunk` items.
- **Project Memory (`memory/project_memory.py`):** `ProjectMemoryStore` records recent queries, matched files, and UTC timestamps per `project_id` with optional JSON persistence under `storage/chroma/memory/<project_id>.json`.

## Citation Generation

- **Citations (`citations/builder.py`):** `build_citations()` converts retrieved chunks into `Citation` objects containing `project_id`, `document_id`, `file_path`, `line_start`, `line_end`, `chunk_id`, `score`, normalized `excerpt`, and `content_hash`.
- **Prompt Safety (`pipeline.py`):** Retrieved context text wraps each excerpt with `wrap_untrusted_content()` so downstream LLM prompts treat repository content strictly as data.

## Configuration

Configured via environment variables in `backend/app/core/config.py` (see `.env.example`):

| Variable | Purpose | Default |
|---|---|---|
| `VECTOR_STORE_PROVIDER` | Primary vector store identifier | `chromadb` |
| `CHROMA_PERSIST_DIR` | Embedded ChromaDB persistence directory | `./storage/chroma` |
| `CHROMA_HOST` | Optional ChromaDB HTTP host (blank = embedded) | `""` |
| `CHROMA_PORT` | ChromaDB HTTP port | `8001` |
| `EMBEDDING_PROVIDER` | `sentence_transformers`, `ollama`, or fallback | `sentence_transformers` |
| `EMBEDDING_MODEL_NAME` | Embedding model name | `all-MiniLM-L6-v2` |
| `RAG_TOP_K_DEFAULT` | Default retrieval chunk count | `5` |
| `MAX_INDEX_FILE_SIZE_KB` | Max file size eligible for indexing | `2048` |

## Chat & Ollama Endpoints (Consumers of `KnowledgeService` & `ModelRouter`)

- **RAG Chat (`backend/app/api/v1/endpoints/chat.py`, `frontend/src/modules/chatbot/RagChatbotPanel.tsx`):**
  - `POST /api/v1/chat/ask` — multi-turn persisted conversations retaining recent turns in context, grounded in `KnowledgeService.retrieve_context()` with file/line citations.
  - `GET /api/v1/chat/{project_id}/conversations` & `GET /api/v1/chat/{project_id}/conversations/{conversation_id}` — persisted conversation history scoped by `project_id` and user ownership.
  - `GET /api/v1/chat/{project_id}/conversations/search?q=...` — search persisted conversations by title or message content.
  - `GET /api/v1/chat/{project_id}/conversations/{conversation_id}/export?format=markdown|json` — export conversations with citations.
- **Ollama Model Manager (`backend/app/api/v1/endpoints/agents.py`, `frontend/src/modules/settings/OllamaModelManager.tsx`):**
  - `GET /api/v1/agents/models/ollama/status` — probes `OLLAMA_BASE_URL/api/tags` and returns connection status plus installed model metadata.
  - `POST /api/v1/agents/models/ollama/pull` — streams real-time NDJSON progress events (`status`, `digest`, `completed`, `total`, `percentage`, `error`) from `OLLAMA_BASE_URL/api/pull` with client-abort cancellation support.

## Test Commands

Run from repository root (`F:\PROJECTS\CODELENS-AI-1`):

```powershell
$env:PYTHONPATH = (Get-Location).Path
.\.venv\Scripts\python.exe -m pytest knowledge_engine/tests backend/tests/test_chat_and_ollama.py -v
.\.venv\Scripts\python.exe -m pytest tests/integration/test_end_to_end_flow.py backend/tests/test_api_and_db.py agent_engine/tests/test_specialists.py -v
```

## Known Limitations

- `sentence-transformers` is an optional dependency (`pyproject.toml` `[project.optional-dependencies].embeddings`) and uses `local_files_only=True`; when neither local SentenceTransformers nor Ollama is available, `HashingFallbackEmbeddingProvider` (`feature_hash_256d`) is used automatically, which provides lexical/feature-hash similarity rather than neural semantic embeddings.
- `HybridRetriever` scans `list_project_chunks(pid)` for lexical scoring, which is fast for typical repository sizes but not backed by a dedicated full-text inverted index (e.g., BM25/SQLite FTS) for very large monorepos.
- `file_filter`, `language_filter`, and `kind_filter` use exact metadata equality matching.
