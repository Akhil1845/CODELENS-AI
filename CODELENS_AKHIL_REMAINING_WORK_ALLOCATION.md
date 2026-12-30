# CodeLens AI — Contributor & AKHIL Remaining Work Allocation

**Audit Date:** 2026-12-30  
**Repository:** `Akhil1845/CODELENS-AI` (`Development` @ `631d5f3`)

---

## 1. Historical Contributor Attribution (`main..Development`, `--no-merges`)

| Contributor | Non-Merge Commits | Primary Areas Authored (Git History) | Integrated in `Development`? |
| --- | ---: | --- | --- |
| `Vishwatej` | 50 | `agent_engine/` orchestrator, `Send()` fan-out, SSE streaming, Groq/HF router, Ollama tests | Yes |
| `AKHIL` | 28 | `Frontend`, `feature/security-testing`, `feature/enterprise-extras`, `feature/vscode-extension`, Phase 3 crypto, `Development` integrations | Yes |
| `ABharath007` | 13 | `intelligence/` module graph, Mermaid diagrams, incremental cache, JS/TS analyzer | Yes |
| `Yeshwanth-45` | 1 | `backend/` Vault, Approvals, Quotas, Audit CSV, Auth rate limiting | Yes |
| `Kiran` | 1 | `devops/` stack detection, Docker/IaC gen, Playwright runner | Yes |
| `lalith-sky` | 1 | `code_engine/` multi-lang AST, `bug_reproducer`, `gdb`/`jdb`/`node` tracers, pipeline tests | Yes |

*Note: All contributor branches are fully merged into `Development` (`631d5f3`). Work already completed by contributors is NOT re-assigned as new work for AKHIL.*

---

## 2. Remaining v1 Work Requiring AKHIL Coordination / Ownership

| Task ID | Req ID | Description | Priority | Current Status | Dependencies | Recommended Branch | Independent? | Est. Hours | Acceptance Criteria |
| --- | --- | --- | --- | --- | --- | --- | --- | ---: | --- |
| `AKHIL-01` | `REQ-12` | Install `semgrep` & `trivy` binaries in backend runtime/Dockerfile & run live scans | **P0** | Partially Tested | Docker / Python env | `feature/security-testing` | Yes | 4h | `GET /security/scanners` reports all 3 available; live fixture scan returns real findings |
| `AKHIL-02` | `REQ-48` | Deploy `docker-compose.prod.yml` + Caddy TLS on a public staging host | **P0** | Partially Implemented | Staging VM + DNS | `Development` | No (infra) | 12h | Live HTTPS health check + login + scan pass on staging domain |
| `AKHIL-03` | `REQ-44` | Render interactive Mermaid SVG canvas & expose ER/module graph views in `ProjectAnalysisPanel.tsx` | **P1** | Partially Tested | `mermaid` npm pkg | `Frontend` | Yes | 6h | Visual SVG diagram renders cleanly with zoom/view toggle & Vitest test |
| `AKHIL-04` | `REQ-23` | Install `tree-sitter` grammars & run live `jdb`/`gdb` container trace E2E | **P1** | Partially Tested | Docker images | `feature/security-testing` | Yes | 10h | Live `execute_with_trace` verified for Python, JS, Java, C, C++ |
| `AKHIL-05` | `REQ-42` | Persist project/user/decision memory in PostgreSQL + full CRUD editor UI | **P1** | Partially Implemented | Postgres migration | `feature/rag-enhancements` | Yes | 16h | Memory survives backend restart; UI lists, edits, and deletes entries |
| `AKHIL-06` | `REQ-43` | Add `POST /knowledge/ollama/pull` stream + hardware/VRAM check UI | **P1** | Partially Implemented | Local Ollama | `feature/rag-enhancements` | Yes | 12h | UI triggers model pull with progress and displays VRAM/RAM check |
| `AKHIL-07` | `REQ-05`, `REQ-06` | Install `pypdf` & `python-docx` + hybrid reranker + live multi-turn chat E2E | **P1** | Partially Tested | Local Ollama | `feature/rag-enhancements` | Yes | 7h | Complex PDFs/DOCX ingest cleanly; multi-turn chat E2E passes |
| `AKHIL-08` | `REQ-46` | Persist MCP servers in PostgreSQL + live stdio/SSE MCP tool execution | **P2** | Partially Implemented | Postgres migration | `feature/agent-observability` | Yes | 32h | Registered MCP server survives restart and executes real tool calls |
| `AKHIL-09` | `REQ-21` | Add OpenTelemetry exporter & router token/cost metering | **P2** | Partially Implemented | OTel SDK | `feature/agent-observability` | Yes | 16h | Spans exported; `/agents/observability` reports real token/cost totals |
| `AKHIL-10` | `REQ-49`, `REQ-04`, `REQ-07`, `REQ-13` | Implement live cloud deployers & live GitHub PR/Actions E2E | **P2** | Partially Implemented | Provider/GH tokens | `feature/devops-deployments` | No (tokens) | 40h | Real deploy + rollback + PR creation verified in sandboxed test repo |
| `AKHIL-11` | `REQ-45`, `REQ-47` | Evaluation dataset CRUD + runner UI & visual custom agent builder | **P2** | Partially Implemented | Agent Engine | `feature/agent-observability` | Yes | 48h | Eval benchmarks run & score agents; custom agent builder persists workflows |
| `AKHIL-12` | `REQ-02`, `REQ-10`, `REQ-38`, `REQ-64` | Multi-stack LLM generator templates, cloud router smoke tests, SIEM sink | **P2** | Partial / Part. Tested | Optional keys | `Development` | Yes | 28h | Generated apps build/run; SIEM webhook emits redacted audit events |
| `AKHIL-13` | `REQ-39` | *(Excluded per owner)* Gmail App Password rotation & `--finalize` | **P3** | Blocked (Owner) | Owner Gmail | `Development` | Owner only | 1h | Only when owner chooses to rotate Gmail App Password |
