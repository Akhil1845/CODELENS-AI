# CodeLens AI — Remaining Roadmap

**Audit Date:** 2026-12-29  
**Current Baseline:** **37.3%** Verified Completion (`25/67`) · **58.2%** Weighted Implementation Progress (`39.0/67.0`)

---

## Phase A — Immediate Unblock & Production Cutover (Critical / High)
1. **Rotate Gmail App Password & Bring Up Local Infra:**
   - Revoke old Gmail App Password in Google Account; start Docker Desktop + Postgres (`5433`) + Redis (`6379`).
   - Run `alembic -c backend/alembic.ini upgrade head`.
   - Run `scripts/migrate_gmail_to_vault.py --verify-smtp --test-recipient <email> --finalize` and test Forgot Password in the browser.
2. **Commit & Staging Smoke Test:**
   - Commit Phase 3 Encrypted Credential Storage on `Development` and fast-forward role branches.
   - Run `docker-compose.prod.yml` + Caddy TLS smoke test and `pg_dump`/`pg_restore` verification.
   - Verify 5-language Docker sandbox execution and install `bandit`/`semgrep`/`trivy` in the backend runtime image.

## Phase B — Feature Completion & UI Wiring (Medium)
3. **Project Intelligence & RAG UIs:**
   - Expose Mermaid Architecture Explorer & Knowledge Graph APIs + UI (`project-intelligence` -> `Frontend`).
   - Add PDF/DOCX parsing + hybrid reranking (`knowledge_engine`) and Ollama Model Manager / Memory Inspector UI.
4. **Agent Observability & MCP:**
   - Add Agent Observability/Cost dashboard, Evaluation dataset runner UI, MCP tool approval UI, and Custom Agent Builder.
5. **Code Engine & DevOps:**
   - Add Tree-sitter AST parsers and Java/C/C++ step-by-step tracing.
   - Wire live cloud deployment APIs (Vercel, Render, Railway, Neon, Supabase) and GitHub PR UI.
6. **Frontend Bundle Optimization:**
   - Split routes with `React.lazy` to eliminate the `>500 kB` Vite chunk warning.

## Phase C — v2.0 Enterprise Scope Decision (Low / Unstarted)
7. Explicitly scope or defer `REQ-50`–`REQ-67` (public developer webhooks, real-time WebSocket collaborative editing, Stripe billing, mobile/desktop clients, multi-region active-active DB, SOC2 collector) before merging `Development` -> `main` for v1.0 release.
