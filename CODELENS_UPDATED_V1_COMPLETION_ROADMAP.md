# CodeLens AI — Updated v1 & Full-Platform Completion Roadmap

**Audit Date:** 2026-12-30  
**Base Branch:** `Development` (`631d5f3`)

---

## Roadmap A — Remaining v1 Release-Critical Requirements (P0 / P1)

| Req ID | Task Name | Priority | Dependencies | Recommended Branch | Est. Effort | Acceptance Criteria |
| --- | --- | --- | --- | --- | --- | --- |
| `REQ-12` | Install `semgrep` & `trivy` binaries in Docker/runtime | **P0** | Docker / pip | `feature/security-testing` | 4h | Live Bandit, Semgrep, and Trivy scans pass on test fixture |
| `REQ-48` | Live staging deployment (`docker-compose.prod.yml` + Caddy TLS) | **P0** | Staging host + DNS | `Development` | 12h | HTTPS health check, auth, and scan succeed on staging domain |
| `REQ-44` | Interactive Mermaid SVG canvas + multi-diagram toggle | **P1** | `mermaid` npm pkg | `Frontend` | 6h | Visual SVG diagram renders in `ProjectAnalysisPanel.tsx` |
| `REQ-23` | Install `tree-sitter` + live `jdb`/`gdb` container trace E2E | **P1** | Docker images | `feature/security-testing` | 10h | All 5 languages execute & trace live in Docker |
| `REQ-42` | PostgreSQL-persisted Agent Memory & CRUD UI | **P1** | Postgres migration | `feature/rag-enhancements` | 16h | Memory persists across restarts; UI edits/deletes entries |
| `REQ-43` | Ollama `pull` stream + hardware/VRAM check UI | **P1** | Local Ollama | `feature/rag-enhancements` | 12h | UI pulls models with progress & shows VRAM status |
| `REQ-05`, `REQ-06` | `pypdf`/`python-docx` + hybrid reranker + live chat E2E | **P1** | Local Ollama | `feature/rag-enhancements` | 7h | Complex PDFs/DOCX parse cleanly; live multi-turn chat passes |

---

## Roadmap B — Important Advanced Capabilities (P2)

| Req ID | Task Name | Priority | Dependencies | Recommended Branch | Est. Effort | Acceptance Criteria |
| --- | --- | --- | --- | --- | --- | --- |
| `REQ-21` | OpenTelemetry trace exporter + real token/cost metering | **P2** | OTel SDK | `feature/agent-observability` | 16h | Real token counts/costs in `/agents/observability` |
| `REQ-46` | DB-persisted MCP servers + live stdio/SSE tool execution | **P2** | Postgres + MCP SDK | `feature/agent-observability` | 32h | Registered MCP tools execute in agent workflows |
| `REQ-45` | Evaluation dataset CRUD & agent benchmark runner UI | **P2** | Agent Engine | `feature/agent-observability` | 32h | Benchmarks run & score agents with saved history |
| `REQ-47` | Visual Custom Agent Builder UI | **P2** | Agent Engine + UI | `feature/agent-observability` | 20h | Users compose & persist custom tool-bound agents |
| `REQ-49`, `REQ-04`, `REQ-07`, `REQ-13` | Live Cloud Deployers & GitHub PR/Actions E2E | **P2** | Provider/GH tokens | `feature/devops-deployments` | 44h | Real deploy, rollback, and PR creation pass E2E |
| `REQ-02`, `REQ-10`, `REQ-38`, `REQ-64` | Multi-stack LLM generator, cloud router smoke tests, SIEM sink | **P2** | Optional keys | `Development` | 35h | Multi-stack generated apps verify; SIEM emits audit logs |

---

## Roadmap C — Enterprise & Future Scope (Deferred / Out of v1)
- **v2 Deferred (13 items):** `REQ-50` (Webhooks), `REQ-51` (Real-Time WS Editing), `REQ-52` (Stripe Billing), `REQ-55` (Multi-Region DB), `REQ-56` (SOC2 Collector), `REQ-57` (GPU Profiler), `REQ-58` (Canary Shifting), `REQ-59` (Marketplace Rev Share), `REQ-60` (Air-Gapped Bundle), `REQ-61` (Fine-Tuning Pipeline), `REQ-63` (Multi-Org Federation), `REQ-66` (HSM Key Backing), `REQ-67` (DR Failover).
- **Out of v1 Scope / N/A (4 items):** `REQ-53` (Native Mobile), `REQ-54` (Electron Desktop), `REQ-62` (Voice-to-Code), `REQ-65` (Legal Counsel Workflow).
- **Owner-Excluded Until Ready:** `REQ-39` (`UNASSIGNED-01` Gmail App Password rotation & `--finalize`).
