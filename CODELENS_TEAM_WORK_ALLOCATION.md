# CodeLens AI — Team Work Allocation

**Audit Date:** 2026-12-29  
**Rule:** Owners are recorded ONLY where explicitly proven in Git commit authors or documented assignments; otherwise marked `Unassigned`.

---

## 1. Documented Contributors (From Git Commit Authors)

| Contributor (Git Author) | Observed Branches / Contributions | Verified Status |
| --- | --- | --- |
| **AKHIL** | `Development`, `Frontend`, `feature/security-testing`, `feature/enterprise-extras`, `feature/vscode-extension`, `Saketh_RAG` (UI wiring), `Lalith_Development` (UI), `main` | Integrated through `705b59e`; uncommitted Phase 3 work on `Development` |
| **Vishwatej** | `origin/Vishwatej-AIagents` (`779767d`) — Multi-agent orchestrator, SSE streaming, `Send()` fan-out, `AgentWorkflowPanel.tsx` | Merged into `Development` (`796ec67`) |
| **Yeshwanth-45** | `origin/Backend---Yesh` (`9f17eb8`) — Credential Vault, Approval Gates, Audit Export, Quotas, Auth Rate Limiting | Merged into `Development` |
| **ABharath007** | `origin/project-intelligence` (`62023b6`) — AST-backed agent/LLM/tech discovery | Merged into `Development` |
| **Kiran** | `origin/DevOps-&-Deployment` (`3c87a1d`) — Stack detection, Docker/IaC generation, Playwright browser test, CI log analyzer | Merged into `Development` |

---

## 2. Recommended Work Allocation (Actionable Backlog)

| Workstream | Tasks | Suggested Assignee | Priority |
| --- | --- | --- | --- |
| **Live Infrastructure & Gmail Cutover** | `UNASSIGNED-01` (Gmail App Password rotation + live SMTP verify), `UNASSIGNED-02` (Docker Postgres/Redis + `alembic upgrade head`), `UNASSIGNED-15` (persistent `VAULT_MASTER_KEY`) | Project Owner / Backend | **Critical** |
| **Security & Code Engine Polish** | `UNASSIGNED-04` (`bandit`/`semgrep`/`trivy` in Docker), `UNASSIGNED-06` (5-lang Docker sandbox run), `UNASSIGNED-07` (Tree-sitter + Java/C/C++ trace) | Security / Testing (`feature/security-testing`) | **High** |
| **DevOps & Production Staging** | `UNASSIGNED-05` (`docker-compose.prod.yml` + Caddy TLS + `pg_dump`/`pg_restore` drill), `UNASSIGNED-11` (live cloud deployers), `UNASSIGNED-13` (GitHub PR UI) | DevOps (`DevOps-&-Deployment`) | **High** |
| **Frontend Polish & Advanced UIs** | `UNASSIGNED-08` (Mermaid/KG UI), `UNASSIGNED-09` (Ollama Manager UI), `UNASSIGNED-10` (Agent Observability/MCP UI), `UNASSIGNED-12` (Vite route code-splitting) | Frontend (`Frontend`) | **Medium** |
| **Intelligence & RAG Enhancements** | Backend APIs for `UNASSIGNED-08` (Mermaid/KG) & `UNASSIGNED-14` (PDF/DOCX + hybrid rerank) | Unassigned (Intelligence / RAG) | **Medium** |
| **Release Gate** | `UNASSIGNED-03` (Commit Phase 3 & fast-forward `main` only after staging + live SMTP verification) | Repo Maintainer | **High** |
