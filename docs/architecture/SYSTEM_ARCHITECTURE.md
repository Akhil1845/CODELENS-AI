# System Architecture

CodeLens AI is structured as a **Modular Monolith**. A single FastAPI application exposes versioned `/api/v1` endpoints, persists domain records into a single PostgreSQL 16 database, coordinates background work via Redis/Celery, indexes project code in a single ChromaDB-backed `knowledge_engine`, and runs workflows via one central LangGraph orchestrator (`agent_engine`).

```mermaid
flowchart TD
    User["User / Browser"] --> FE["Member 1: frontend (React 18 + Vite)"]
    FE -->|HTTP /api/v1| API["Member 2: backend (FastAPI)"]
    API --> DB["PostgreSQL 16 + Alembic"]
    API --> Redis["Redis + Celery Worker"]
    API --> Storage["Isolated Storage (storage/projects)"]
    API --> Intel["Member 3: intelligence"]
    API --> RAG["Member 5: knowledge_engine (ChromaDB)"]
    API --> Orch["Member 4: agent_engine (LangGraph)"]
    API --> Code["Member 6: code_engine (AST + Docker Sandbox)"]
    API --> Sec["Member 7: security_qa (Bandit/Semgrep/Trivy/Pytest)"]
    API --> DevOps["Member 8: devops (GitHub/Docker/Health)"]
    Orch --> Intel
    Orch --> RAG
    Orch --> Code
    Orch --> Sec
    Orch --> DevOps
    Orch --> LLM["ModelRouter (Ollama / Optional Cloud LLMs)"]
```

## Core Design Rules

- **Single Database**: Only `backend/app/database/` and `backend/app/models/` manage database engines and tables.
- **No Raw Code in PostgreSQL**: Source workspaces live under `storage/projects/<project_id>/`; PostgreSQL stores metadata, hashes, reports, findings, and execution logs.
- **Consistent `project_id`**: Every module validates and propagates the same `project_id` across storage, RAG, SQLAlchemy records, and LangGraph state.
