# CodeLens AI — Deployment & Integration Test Report

**Audit Date:** 2026-12-30 | **Commit:** `53bd2ac`

- **Dockerfiles, IaC Generators & SSRF-Guarded Health Probes (`devops/tests/`):** **PASS**.
- **Cloud Hosting Deployers (`REQ-49` — Vercel, Render, Railway, Neon, Supabase):** **PARTIAL PASS** — Vault-backed, approval-gated `POST /api/v1/deployment/cloud/deploy` verifies provider API authentication (`status: "provider_ready"`), but does **not** provision live cloud resources (`deployed: False`).
- **GitHub Integration (`REQ-07`, `REQ-13`):** **PARTIAL PASS** — `GET /github/status`, `/inspect` (URL validation), `/prepare-pr` (protected `main` guard), and CI log analysis pass in tests; live remote PR creation & GitHub Actions API triggers were not executed against an external repo.
- **Production Staging (`REQ-48` — `docker-compose.prod.yml` + `Caddyfile`):** **BLOCKED** — Compose configuration is valid, but live HTTPS/TLS staging deployment was not executed (no public staging VM/DNS domain).
- **Backup & Restore (`REQ-14`):** **PARTIAL PASS** — `scripts/backup_postgres.py` verified previously; live Postgres `5433` was offline post-restart during this run.
