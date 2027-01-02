# CodeLens AI — Production Readiness Report

**Assessment Date:** 2026-12-28  
**Current Classification:** **3. FUNCTIONAL WITH KNOWN ISSUES** (Not yet production-ready)

---

## 1. What Is Verified & Working
- **Core Platform & Persistence:** FastAPI (`/api/v1`), PostgreSQL 16 (with Alembic `20261227_0002`), Redis 7, and persistent ChromaDB all operate cleanly together.
- **Security Controls Verified Live:**
  - Redis-backed JWT revocation on `/auth/logout` (`401` on token reuse).
  - Cross-tenant isolation across Organizations, Projects (`404`), and Credential Vault (`404`).
  - Vault AES-GCM encryption at rest with masked API responses.
  - SSRF loopback blocking on `POST /api/v1/deployment/health` (`127.0.0.1` -> `blocked`).
  - Secret, OWASP, prompt-injection, and CycloneDX SBOM scanning.
  - Corrupted ZIP upload rejection (`422`) and infinite-loop execution timeout (`2s` -> `blocked`).
- **AI & Local LLM:** Project Intelligence, 14-agent LangGraph registry + execution, and Ollama (`llama3.2:3b`) RAG chat with source citations all succeeded end-to-end.
- **Frontend:** All 9 authenticated routes, Light/Dark themes, reload persistence, and form validation passed with 0 browser console or HTTP 4xx/5xx errors.

---

## 2. Prioritized Remediation Plan Before Production

### P0 — Must Fix Before Production Release
1. **Fix Celery Task Discovery (`FAIL-001`):** Add `include=["backend.app.jobs.tasks"]` in `backend/app/jobs/celery_app.py` so background indexing and workflow jobs execute instead of remaining `queued`.
2. **Pre-Cache / Align Docker Sandbox Images (`FAIL-002`):** Pre-pull `python:3.12-slim`, `node:20-alpine`, `gcc:14-bookworm`, and `eclipse-temurin:21-jdk-alpine` (or configure `codelens-sandbox:latest`) in the deployment image/host, and check local image availability before running `docker run` so user executions do not time out pulling images.

### P1 — High-Priority Hardening
3. **Install CLI Security Scanners in Runtime Image:** Include `bandit`, `semgrep`, and `trivy` in the backend Docker image so SAST/CVE scans augment the built-in scanners.
4. **Rotate Local Developer Secrets:** Rotate the Gmail App Password stored in local `.env` before sharing or deploying, and generate fresh production `SECRET_KEY` and `VAULT_MASTER_KEY` values (`APP_ENV=production`).
5. **Input Validation on `/github/inspect` (`FAIL-003`):** Reject malformed `repo_url` values with HTTP `422`.

### P2 — Feature Completeness & UX Polish
6. **Full NL Project Generator (`PARTIAL-001`):** Expand `POST /api/v1/generator` from static `templateId` snippets to full multi-file project generation + build verification if required for release scope.
7. **Frontend Polish (`UI-OBS-01..03`):** Gate protected-page signed-out fallback on `authLoading`, fix dark-mode utility button classes, and clear password state when switching AuthDialog tabs.
