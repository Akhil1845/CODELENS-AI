# CodeLens AI — Agent & RAG Test Report

**Audit Date:** 2026-12-30 | **Commit:** `53bd2ac`

- **RAG Pipeline (`knowledge_engine/tests/test_rag_pipeline.py`):** **PASS** — `pypdf` and `python-docx` installed; PDF `[Page N]` and DOCX `[Section N]` citations, hybrid BM25 + vector reranking, and project isolation verified.
- **Multi-Turn Chat, Search, Export & Voice (`test_chat_and_ollama.py`, `test_v2_final_scope.py`):** **PASS** — Multi-turn persistence, org/user isolation (`403`/`404`), Markdown/JSON export, and `/chat/voice-command` intent routing pass.
- **Persistent Project Memory (`test_stage_e_completion.py`):** **PASS** — PostgreSQL-backed `ProjectMemoryRecord` CRUD (`GET/POST/PATCH/DELETE`) verified.
- **Ollama Live Daemon (`127.0.0.1:11434`):** **PARTIAL PASS** — `/api/tags` returned `200 OK` (`nomic-embed-text:latest`, `llama3.2:3b`), `test_ollama_status_and_pull_streaming` passed; live `/api/embeddings` cold-start timed out at `15.0s` (`httpcore.ReadTimeout`).
- **Multi-Agent Orchestrator & Evaluations (`agent_engine/tests/`, `test_stage_e_completion.py`):** **PARTIAL PASS** — LangGraph `Send()` fan-out, SSE streaming, approval resume, and `EvaluationRunRecord` pass; live cloud LLM keys, provider token-cost metering (`REQ-21`), and live stdio/SSE MCP tool execution (`REQ-46`) remain partial.
