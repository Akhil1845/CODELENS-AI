# Shared Development Rules

All eight CodeLens AI contributors must strictly follow these 15 engineering rules:

1. **One Shared GitHub Repository**: All code lives in this single modular monolith repository.
2. **Module Ownership**: Each member owns their assigned directory (`frontend/`, `backend/`, `intelligence/`, `agent_engine/`, `knowledge_engine/`, `code_engine/`, `security_qa/`, `devops/`).
3. **Shared Schemas**: All cross-module data structures live in `shared/schemas/` and `shared/contracts/`.
4. **No Duplicate Database Configuration**: Only `backend/` defines SQLAlchemy models, sessions, and Alembic migrations.
5. **No Duplicate RAG Pipelines**: Every agent and service must consume `knowledge_engine.service.get_knowledge_service()`.
6. **Single Central Orchestrator**: All multi-agent workflows run through `agent_engine/orchestrator/graph.py`.
7. **No Hardcoded API Keys**: Credentials are read exclusively from environment variables via `backend/app/core/config.py`.
8. **Respect Module Boundaries**: Never edit another member's module without prior coordination.
9. **Documented Interfaces**: Every module exposes typed Python Protocols or OpenAPI endpoints.
10. **Mandatory Tests**: Every module includes executable pytest or Vitest tests in its `tests/` folder.
11. **Verified Integrations**: Cross-module changes must pass `tests/integration/`.
12. **Pull Requests Required**: Direct pushes to `main` are prohibited; use `feature/<module>-<name>` branches.
13. **Healthy `main` Branch**: CI (`ruff`, `pytest`, `tsc`, `vitest`, `vite build`) must pass on `main`.
14. **Coordinated Breaking Changes**: Changes to `/api/v1` contracts or `shared/` require sign-off from affected owners.
15. **Keep Docs Current**: Update architecture and integration docs alongside code changes.
