# CodeLens AI — Bugs & Blockers Register

**Audit Date:** 2026-12-30 | **Commit:** `53bd2ac`

## 1. Confirmed Defects / Gaps (0 Critical/High Functional Failures in Automated Suites)

| ID | Req ID | Severity | Module | Summary & Reproduction | Owner |
| --- | --- | --- | --- | --- | --- |
| `E2E-GAP-01` | `REQ-49` | **Medium** | `backend/app/api/v1/endpoints/deployment.py` | `/deployment/cloud/deploy` verifies provider auth only (`deployed: False`) rather than executing end-to-end provisioning. | Kiran (`DevOps-&-Deployment`) |
| `E2E-GAP-02` | `REQ-46` | **Medium** | `backend/app/api/v1/endpoints/agents.py` | MCP servers are DB-persisted (`McpServerRecord`), but live stdio/SSE MCP client tool execution is not yet wired. | Vishwatej (`Vishwatej-AIagents`) |
| `E2E-GAP-03` | `REQ-21` | **Medium** | `agent_engine/` | No OpenTelemetry distributed trace exporter; `/agents/observability` reports `not_reported` unless router populates `token_usage`. | Yeshwanth + Vishwatej |
| `E2E-GAP-04` | `REQ-12` | **Medium** | `security_qa/` | `semgrep` & `trivy` CLI binaries are not installed in local `.venv`/PATH (`bandit` is installed). | Lalith (`Lalith_Development`) |
| `E2E-GAP-05` | `REQ-41` | **Low** | `Ollama` (`127.0.0.1:11434`) | Cold-start `/api/embeddings` for `nomic-embed-text:latest` exceeded `15.0s` (`ReadTimeout`). Warm-up or higher timeout (`30s`) recommended. | Saketh / Infra |
| `E2E-HYG-01` | — | **Low** | `mobile/`, `desktop/` | `mobile/dist-test/` and `desktop/dist-test/` appear untracked in `git status` after running `tsc -p tsconfig.test.json`. Add `dist-test/` to `.gitignore`. | AKHIL |

## 2. External Infrastructure Blockers (Current Post-Restart Session)
1. **Docker Desktop Engine Offline (`REQ-09`, `REQ-40`):** `//./pipe/dockerDesktopLinuxEngine` was not running after server restart, blocking live Postgres (`5433`), Redis (`6379`), and Docker sandbox container tests in this session.
2. **No Public Staging VM / DNS (`REQ-48`):** Blocks live Caddy HTTPS/TLS verification.
3. **Owner-Excluded Gmail Rotation (`REQ-39`):** Intentionally excluded per `UNASSIGNED-01`.
