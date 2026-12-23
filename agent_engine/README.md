# Multi-Agent Engine (`agent_engine/`)

**Owner:** Member 4 — Multi-Agent Engine

## Responsibilities
- Central LangGraph `StateGraph` orchestrator (`orchestrator/`, `workflows/`, `state/`)
- Shared `BaseAgent` registry and dependency ordering (`registry/`)
- Local Ollama & optional cloud LLM adapters (`providers/`, `model_router/`)
- Human approval checkpoints and output contract evaluation (`checkpoints/`, `evaluation/`)
- Specialist agent wrappers delegating to domain modules (`agents/`, `tools/`)

## Boundaries
- Orchestrates specialist modules via documented contracts; must never duplicate AST parsing, RAG indexing, security scanning, or DevOps execution logic inside agents.
