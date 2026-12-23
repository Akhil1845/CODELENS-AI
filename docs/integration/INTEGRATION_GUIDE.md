# Module Integration Guide

How the eight modules connect end-to-end without circular dependencies or duplicated infrastructure.

## Request & Workflow Lifecycle

```mermaid
sequenceDiagram
    participant FE as Frontend (M1)
    participant BE as Backend FastAPI (M2)
    participant INT as Intelligence (M3)
    participant RAG as Knowledge Engine (M5)
    participant AG as LangGraph Orchestrator (M4)
    participant CODE as Code Engine (M6)
    participant SEC as Security QA (M7)
    participant OPS as DevOps (M8)

    FE->>BE: POST /api/v1/projects/import
    BE->>INT: RepositoryIngestionService.clone / FileStorageService
    BE->>RAG: KnowledgeService.ingest_project(project_id, workspace)
    FE->>BE: POST /api/v1/agents/run
    BE->>AG: CentralOrchestrator.execute(project_id, workspace)
    AG->>INT: ProjectAnalysisAgent -> analyze_project
    AG->>RAG: RagDiscoveryAgent -> ingest/retrieve
    AG->>CODE: CodeAnalysisAgent -> analyze_project
    AG->>SEC: SecurityAgent -> scan_project
    AG->>OPS: DevOpsAgent -> inspect_repository
    AG-->>BE: Aggregated AgentOutputs + Evaluations
    BE-->>FE: JSON AgentRunResponse + Persisted Findings
```

## Integration Checklist for Team Members

- Always accept and validate `project_id` via `shared.utilities.validate_project_id`.
- Always return Pydantic models defined in `shared/schemas/` or `shared/contracts/`.
- Never read `.env` outside `backend/app/core/config.py`; call `get_settings()`.
