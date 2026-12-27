# CodeLens AI

**Evidence-Backed AI Software Engineering Platform (Modular Monolith)**

CodeLens AI ingests software repositories (GitHub URLs, ZIP archives, local project directories, deployed URLs, or natural-language specifications), builds a project-isolated RAG knowledge base, coordinates specialized LangGraph agents, analyzes source code and security surfaces, and produces verifiable, evidence-classified engineering reports.

## Key Architectural Principles

1. **Modular Monolith First**: One repository, one FastAPI backend (`/api/v1`), one PostgreSQL 16 database, one Redis broker, one ChromaDB RAG knowledge service, and one central LangGraph orchestrator.
2. **Evidence-Only Reporting**: Every discovery or finding is classified as `source_confirmed`, `configuration_confirmed`, `runtime_verified`, `inferred`, `unknown`, `not_detected`, `not_implemented`, or `blocked`. Never fabricate agent outputs, LLM integrations, or test results.
3. **Strict Sandbox Isolation**: Untrusted repository code is inspected statically first and executes only inside ephemeral Docker containers (`--network=none`, memory/CPU/timeout limits).
4. **8-Member Parallel Ownership**: Clean directory boundaries and typed Python Protocols (`shared/contracts/`) allow eight developers to build simultaneously without merge conflicts.

## Quick Start (Windows PowerShell)

```powershell
# 1. Setup virtual environment, Python packages, and frontend npm dependencies
.\scripts\setup.ps1

# 2. Optional: start PostgreSQL 16, Redis 7, ChromaDB, backend, worker, frontend with Docker
docker compose up -d

# 3. Or run local FastAPI + Vite dev servers directly
.\scripts\dev.ps1
```

OpenAPI interactive docs: `http://localhost:8000/docs`  
Frontend UI: `http://localhost:5173`

## Documentation Index

- [System Architecture](docs/architecture/SYSTEM_ARCHITECTURE.md)
- [Module Dependencies](docs/architecture/MODULE_DEPENDENCIES.md)
- [Agent Architecture](docs/architecture/AGENT_ARCHITECTURE.md)
- [RAG Architecture](docs/architecture/RAG_ARCHITECTURE.md)
- [API Contracts](docs/integration/API_CONTRACTS.md)
- [Integration Guide](docs/integration/INTEGRATION_GUIDE.md)
- [Backend Startup and Database Guide](backend/README.md)
- [Member Responsibilities](docs/team/MEMBER_RESPONSIBILITIES.md)
- [Development Rules](docs/team/DEVELOPMENT_RULES.md)
- [Local Setup Guide](docs/development/LOCAL_SETUP.md)
- [Deployment Guide](docs/deployment/DEPLOYMENT_GUIDE.md)
- [Contributing Guide](CONTRIBUTING.md)
