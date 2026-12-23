# RAG and Knowledge Engine (`knowledge_engine/`)

**Owner:** Member 5 — RAG and Knowledge Engine

## Responsibilities
- Source file and documentation ingestion (`ingestion/`)
- Code-aware parsing and chunking preserving `file_path`, `line_start`, `line_end` (`parsing/`, `chunking/`)
- Secret redaction prior to embedding
- Embedding provider abstraction (`SentenceTransformers`, `Ollama`) (`embeddings/`)
- Primary ChromaDB vector store with strict `project_id` isolation (`vector_store/`)
- Incremental indexing (`indexing/`, `metadata/`)
- Hybrid semantic + keyword retrieval and reranking (`retrieval/`, `reranking/`)
- Citation generation and project memory (`citations/`, `memory/`)

## Public Interface
All agents and backend endpoints consume `KnowledgeService` via `knowledge_engine/service.py` (`KnowledgeServiceProtocol` in `shared/contracts/module_interfaces.py`).
No module may create a second independent RAG pipeline.
