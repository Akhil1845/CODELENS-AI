# Module Dependencies & Contracts

All cross-module calls flow through typed schemas and protocols in `shared/`.

```mermaid
flowchart LR
    Shared["shared/ (Schemas, Enums, Contracts, Safety Utils)"]
    FE["frontend/"] -->|/api/v1 JSON| BE["backend/"]
    BE --> Shared
    BE --> Intel["intelligence/"]
    BE --> RAG["knowledge_engine/"]
    BE --> Agents["agent_engine/"]
    BE --> Code["code_engine/"]
    BE --> Sec["security_qa/"]
    BE --> DevOps["devops/"]

    Agents --> Shared
    Agents --> Intel
    Agents --> RAG
    Agents --> Code
    Agents --> Sec
    Agents --> DevOps

    Intel --> Shared
    RAG --> Shared
    Code --> Shared
    Sec --> Shared
    DevOps --> Shared
```

## Permitted Dependency Rules

1. Every Python module may import `shared.*`.
2. `frontend/` may ONLY communicate with `backend/` via HTTP `/api/v1`.
3. `agent_engine/` orchestrates `intelligence/`, `knowledge_engine/`, `code_engine/`, `security_qa/`, and `devops/` via `agent_engine/tools/shared_tools.py`.
4. Domain modules (`intelligence/`, `knowledge_engine/`, `code_engine/`, `security_qa/`, `devops/`) must NOT import `frontend/` or create independent FastAPI apps or databases.
