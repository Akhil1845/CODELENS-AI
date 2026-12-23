# Eight-Member Team Ownership & Responsibilities

| Member | Role | Owned Directory | Core Tech | Primary Responsibilities |
|---|---|---|---|---|
| **Member 1** | Frontend | `frontend/` | React 18, TypeScript, Vite, Tailwind, Radix UI, TanStack Query, Axios | UI dashboard, import wizard, project workspace tabs, RAG chatbot, API consumption |
| **Member 2** | Backend & DB | `backend/` | FastAPI, SQLAlchemy 2, Alembic, PostgreSQL 16, Redis, Celery, PyJWT | Auth/RBAC, project persistence, safe uploads, central API routers, jobs, audit logs |
| **Member 3** | Project Intelligence | `intelligence/` | GitPython, TOML/JSON/AST scanners | Repo ingestion, evidence-backed language/framework/API/LLM/agent/RAG discovery |
| **Member 4** | Multi-Agent Engine | `agent_engine/` | LangGraph, LangChain Core, Ollama & Cloud Adapters | Central `StateGraph`, `AgentRegistry`, `ModelRouter`, checkpoints, evaluation |
| **Member 5** | RAG & Knowledge Engine | `knowledge_engine/` | ChromaDB, SentenceTransformers/Ollama embeddings | Code-aware chunking, secret redaction, project-isolated hybrid retrieval, citations |
| **Member 6** | Code Engine | `code_engine/` | Python AST, Docker Sandbox | Complexity & duplicate analysis, trace parsing, isolated container execution |
| **Member 7** | Security & QA | `security_qa/` | Bandit, Semgrep, Trivy, Pytest | Secret scanning, OWASP checks, dependency CVEs, prompt-injection policies, test drafts |
| **Member 8** | DevOps & GitHub | `devops/` | GitPython, GitHub REST API, Docker Compose, Playwright | Git/Docker inspection, CI/CD checks, approval-gated PR & deploy adapters, health probes |
