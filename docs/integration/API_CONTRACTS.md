# API Contracts (`/api/v1`)

All HTTP endpoints are served by the central FastAPI backend (`backend/app/main.py`) with interactive OpenAPI documentation at `/docs` and schema at `/api/v1/openapi.json`.

## Endpoints Summary

| Method | Endpoint | Purpose | Request Body |
|---|---|---|---|
| `GET` | `/api/v1/health` | Observed platform health (API, DB, Redis, Vector Store) | — |
| `POST` | `/api/v1/auth/register` | Register user + issue JWT | `RegisterRequest` |
| `POST` | `/api/v1/auth/login` | Authenticate user + issue JWT | `LoginRequest` |
| `GET` | `/api/v1/auth/google/config` | Return Google Web Client ID and one-time sign-in nonce | — |
| `POST` | `/api/v1/auth/google` | Verify Google ID token and issue CodeLens JWT | `GoogleSignInRequest` |
| `POST` | `/api/v1/auth/password/forgot` | Request a one-time email reset link without revealing account existence | `PasswordResetRequest` |
| `POST` | `/api/v1/auth/password/reset` | Set a new password with a valid one-time reset token | `PasswordResetConfirmRequest` |
| `GET` | `/api/v1/users/me` | Current authenticated user | Bearer JWT |
| `GET` | `/api/v1/users` | List users (Admin/Owner only) | Bearer JWT |
| `GET` | `/api/v1/projects` | List projects | — |
| `POST` | `/api/v1/projects` | Create project workspace | `CreateProjectRequest` |
| `POST` | `/api/v1/projects/import` | Import GitHub/local/spec & auto-index | `ProjectImportRequest` |
| `GET` | `/api/v1/projects/{project_id}` | Get project metadata | — |
| `POST` | `/api/v1/projects/{project_id}/upload` | Safe ZIP archive upload & extract | `multipart/form-data` |
| `GET` | `/api/v1/projects/{project_id}/files` | List synced project file metadata | — |
| `GET` | `/api/v1/projects/{project_id}/report` | Aggregate reports, findings & runs | — |
| `POST` | `/api/v1/intelligence/analyze` | Static discovery & architecture report | `ProjectScopedRequest` |
| `POST` | `/api/v1/knowledge/ingest` | Ingest workspace into shared RAG | `ProjectScopedRequest` |
| `POST` | `/api/v1/knowledge/retrieve` | Hybrid RAG retrieval with citations | `KnowledgeRetrieveRequest` |
| `POST` | `/api/v1/knowledge/{project_id}/reindex` | Full project reindex | — |
| `DELETE` | `/api/v1/knowledge/{project_id}` | Delete project vector index | — |
| `POST` | `/api/v1/chat/ask` | RAG-grounded project Q&A | `ChatAskRequest` |
| `GET` | `/api/v1/chat/{project_id}/conversations` | List project conversations | — |
| `GET` | `/api/v1/agents/registry` | List registered LangGraph agents | — |
| `GET` | `/api/v1/agents/models` | Inspect LLM provider availability | — |
| `POST` | `/api/v1/agents/run` | Execute LangGraph workflow | `AgentRunRequest` |
| `POST` | `/api/v1/code/analyze` | AST & complexity code analysis | `ProjectScopedRequest` |
| `POST` | `/api/v1/code/execute` | Docker-sandboxed Python execution | `CodeExecuteRequest` |
| `POST` | `/api/v1/debugging/analyze-trace` | Parse stack trace frames | `DebugTraceRequest` |
| `POST` | `/api/v1/security/scan` | Secrets, OWASP, Bandit, Semgrep, Trivy | `ProjectScopedRequest` |
| `POST` | `/api/v1/testing/run` | Docker-sandboxed pytest run | `ProjectScopedRequest` |
| `POST` | `/api/v1/testing/generate` | AST-based pytest skeleton drafts | `TestGenerateRequest` |
| `POST` | `/api/v1/github/inspect` | Read-only Git/Docker/CI inspection | `GitHubInspectRequest` |
| `POST` | `/api/v1/github/prepare-pr` | Approval-gated PR payload | `GitHubPreparePRRequest` |
| `POST` | `/api/v1/deployment/prepare` | Approval-gated deploy plan | `DeploymentPrepareRequest` |
| `POST` | `/api/v1/deployment/health` | Live HTTP probe against target URL | `DeploymentHealthRequest` |
| `GET` | `/api/v1/reports/{project_id}` | List persisted analysis reports | — |

Password reset tokens expire after 15 minutes and are accepted once. The forgot
endpoint always returns HTTP 202 with the same generic message for known and
unknown email addresses, and limits reset email requests to one per address per
minute. The frontend must provide a `/reset-password` screen that reads the
`token` query parameter and submits it to the reset endpoint.
