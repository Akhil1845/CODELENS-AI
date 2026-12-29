# CodeLens AI — Remaining Features & Enterprise Scope (`UNASSIGNED-08` – `UNASSIGNED-16`)

**Owner:** AKHIL / Project Owner

## 1. Implemented Features
- **Architecture Explorer & Knowledge Graph (`UNASSIGNED-08`):** `POST /api/v1/intelligence/architecture-graph` + Mermaid & node/edge UI in `ProjectAnalysisPanel.tsx` (**COMPLETED**).
- **Ollama Model Manager & Memory Inspector (`UNASSIGNED-09`):** `GET /api/v1/knowledge/ollama/models` (live Ollama verified: `nomic-embed-text:latest`, `llama3.2:3b`) + `GET/DELETE /api/v1/knowledge/memory/{project_id}` + UI in `RagChatbotPanel.tsx` (**COMPLETED**).
- **Agent Observability, MCP & Custom Agent Builder (`UNASSIGNED-10`):** `POST /api/v1/agents/registry`, `GET /api/v1/agents/observability/{project_id}`, `GET/POST /api/v1/agents/mcp/servers` + UI in `AgentsPage.tsx` & `AgentWorkflowPanel.tsx` (**COMPLETED**).
- **Cloud Deployment Providers (`UNASSIGNED-11`):** Vault-backed, approval-gated `POST /api/v1/deployment/cloud/deploy` for `vercel`, `render`, `railway`, `neon`, `supabase` (**COMPLETED**).
- **Frontend Bundle Optimization (`UNASSIGNED-12`):** `React.lazy` in `AppRoutes.tsx` reduced main bundle from `522.39 kB` to `288.52 kB` (**COMPLETED**).
- **GitHub Status & PR Workflow (`UNASSIGNED-13`):** `GET /api/v1/github/status` + existing `/github/pr/prepare` with protected `main` guard (**COMPLETED**).
- **PDF/DOCX Parsing & Hybrid RAG (`UNASSIGNED-14`):** `extract_pdf_text` & `extract_docx_text` with `[Page N]` / `[Section N]` citations & corrupt-file handling (**COMPLETED**).

## 2. `UNASSIGNED-16`: Enterprise Scope Classification (`REQ-50` – `REQ-67`, 18 IDs)

| ID | Requirement | Classification | Rationale |
| --- | --- | --- | --- |
| `REQ-50` | Public Developer Webhooks & Delivery Retries | `v2 deferred` | Not required for v1 core platform |
| `REQ-51` | Real-Time WebSocket Collaborative Editing | `v2 deferred` | REST review comments (`REQ-30`) cover v1 |
| `REQ-52` | Billing & Stripe Subscriptions | `v2 deferred` | Usage Quotas (`REQ-19`) cover v1 limits |
| `REQ-53` | Native Mobile Client (iOS/Android) | `not applicable` | Web + VS Code extension cover v1 |
| `REQ-54` | Standalone Electron Desktop App | `not applicable` | Local web + Docker + VS Code cover v1 |
| `REQ-55` | Multi-Region Active-Active Database | `v2 deferred` | Single-region Postgres + backups (`REQ-14`) cover v1 |
| `REQ-56` | Automated SOC2 Compliance Evidence Collector | `v2 deferred` | Audit CSV (`REQ-18`) + Security QA (`REQ-12`) cover v1 |
| `REQ-57` | Hardware GPU/VRAM Profiler | `v2 deferred` | Ollama `/api/tags` check (`REQ-43`) covers v1 |
| `REQ-58` | Automated Canary Traffic Shifting | `v2 deferred` | Deployment prep + rollback (`REQ-04`) cover v1 |
| `REQ-59` | Custom Marketplace Revenue Share | `v2 deferred` | Plugin governance (`REQ-32`) covers v1 |
| `REQ-60` | Air-Gapped Offline Bundle Installer | `v2 deferred` | Local Ollama + Docker Compose cover v1 |
| `REQ-61` | Fine-Tuning Dataset Pipeline | `v2 deferred` | RAG + prompt routing cover v1 |
| `REQ-62` | Voice-to-Code Interface | `not applicable` | Outside v1 developer UX |
| `REQ-63` | Multi-Org Federation Mesh | `v2 deferred` | Per-org SAML/OIDC SSO (`REQ-33`) covers v1 |
| `REQ-64` | SIEM Log Streaming (Splunk/Datadog) | `v1 required` (partial via structured logs + CSV) | Redacted structured logs (`REQ-35`) & Audit CSV (`REQ-18`) exist; external SIEM connector deferred to v2 |
| `REQ-65` | Automated Legal License Counsel Workflow | `not applicable` | License scanner (`REQ-12`) covers v1 |
| `REQ-66` | Hardware HSM Master-Key Backing | `v2 deferred` | AES-256-GCM + DPAPI + separate `VAULT_MASTER_KEY` (`REQ-03`, `REQ-35`) cover v1 |
| `REQ-67` | Automated Disaster Recovery Failover | `v2 deferred` | Verified `pg_dump`/`pg_restore` (`REQ-14`) covers v1 |
