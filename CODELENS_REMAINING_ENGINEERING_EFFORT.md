# CodeLens AI — Remaining Engineering Effort Estimation

**Audit Date:** 2026-12-30  
**Note:** Estimates below are engineering estimates, not guaranteed delivery dates. Shared infrastructure is not double-counted across requirements.

---

## 1. Incomplete v1 Requirements (`REQ-01` – `REQ-49`, `REQ-64`)

| Req ID | Complexity | Est. Hours | Technical Dependencies | Backend / DB / Frontend / Tests Needed |
| --- | --- | ---: | --- | --- |
| `REQ-01` | Small | 5h | `intelligence/` | Expose `mermaid.py` ER/module views via API + E2E test |
| `REQ-02` | Medium | 16h | LLM key / Ollama | Expand LLM-driven multi-stack templates + sandbox build verification |
| `REQ-04` | Medium | 16h | Provider APIs | Connect deployment prep to live provider deployment status |
| `REQ-05` | Small | 4h | `pypdf`, `python-docx` | Add dependencies, hybrid reranker, and complex PDF test |
| `REQ-06` | Small | 3h | Ollama / LLM | Multi-turn live browser chat E2E test |
| `REQ-07` | Medium | 12h | GitHub OAuth/PAT | Live test-repo PR creation & review E2E |
| `REQ-10` | Small | 3h | Cloud LLM keys | Live smoke tests for OpenAI/Anthropic/Gemini/Groq/HF |
| `REQ-12` | Small | 4h | `semgrep`, `trivy` | Install binaries in Dockerfile & `.venv`, run live scan tests |
| `REQ-13` | Small | 4h | GitHub Actions PAT | Live workflow trigger/log inspection test |
| `REQ-21` | Medium | 16h | OpenTelemetry SDK | Add OTel exporter + model router token/cost metering |
| `REQ-23` | Medium | 10h | `tree-sitter`, Docker | Install `tree-sitter` grammars + live `jdb`/`gdb` container E2E |
| `REQ-38` | Small | 4h | Ollama / LLM | Live specialist workflow E2E verification |
| `REQ-39` | Small | 1h | Owner Gmail | *(Excluded `UNASSIGNED-01`)* Owner rotation + `--finalize` |
| `REQ-42` | Medium | 16h | PostgreSQL | DB table/migration for memory + CRUD UI in `RagChatbotPanel.tsx` |
| `REQ-43` | Medium | 12h | Local Ollama | `POST /knowledge/ollama/pull` stream + VRAM check + UI |
| `REQ-44` | Small | 6h | `mermaid` npm pkg | Interactive SVG Mermaid renderer + ER/module toggle in `ProjectAnalysisPanel.tsx` |
| `REQ-45` | Large | 32h | Postgres + Agent Engine | Eval dataset DB/API + benchmark runner UI |
| `REQ-46` | Large | 32h | Postgres + MCP SDK | DB-persisted MCP servers + real stdio/SSE tool execution |
| `REQ-47` | Medium | 20h | Agent Engine + UI | Visual custom agent & tool-binding workflow builder |
| `REQ-48` | Medium | 12h | Staging VM + DNS | Live `docker-compose.prod.yml` + Caddy HTTPS smoke test |
| `REQ-49` | Large | 32h | Vercel/Render/etc. keys | Real deploy/status API integrations for 5 cloud providers |
| `REQ-64` | Medium | 12h | SIEM endpoint | Async Splunk/Datadog webhook/stream sink + tests |

---

## 2. Effort Totals

- **Remaining v1 Engineering Effort (22 incomplete/partial v1 items):** **~262 hours** (~**33 working days** / **~6.5 engineering weeks** for 1 engineer, or **~3–4 weeks** with parallelization).
  - **P0 Staging & Scanner Readiness (`REQ-12`, `REQ-48`):** **~16 hours (~2 working days)**.
  - **P1 Core UX & Quality Polish (`REQ-01`, `REQ-05`, `REQ-06`, `REQ-23`, `REQ-42`, `REQ-43`, `REQ-44`):** **~57 hours (~7 working days)**.
  - **P2 Advanced Agent, Cloud & SIEM Features (`REQ-02`, `REQ-04`, `REQ-07`, `REQ-10`, `REQ-13`, `REQ-21`, `REQ-38`, `REQ-45`, `REQ-46`, `REQ-47`, `REQ-49`, `REQ-64`):** **~188 hours (~23.5 working days)**.
  - **External/Owner Blocker (`REQ-39`):** **~1 hour** (excluded per `UNASSIGNED-01`).
- **Deferred v2 / Out-of-Scope Effort (`REQ-50`–`REQ-63`, `REQ-65`–`REQ-67`, 17 items):** **~600–900+ hours** (outside v1 release scope).
