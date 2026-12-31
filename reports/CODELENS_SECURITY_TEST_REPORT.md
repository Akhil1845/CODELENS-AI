# CodeLens AI — Security Test Report

**Audit Date:** 2026-12-30 | **Commit:** `53bd2ac`

- **Authentication & CSRF (`test_session_csrf_security.py`):** **PASS** — HttpOnly cookie sessions, CSRF double-submit protection, JWT `jti` revocation, and RBAC checks pass.
- **SEC-001 & SEC-002 (`test_enterprise_extras.py`):** **PASS** — SSO creation requires Org OWNER/ADMIN; Plugin approval rejects owner self-approval.
- **Vault & Phase 3 Crypto (`test_phase3_encrypted_storage.py`, `test_env_crypto.py`):** **PASS** — AES-256-GCM encryption at rest, Admin-only system SMTP & master-key rotation, `.env` untracked in Git (`git ls-files ".env*"` returns `.env.example` only).
- **SSRF & Input Validation (`webhooks.py`, `audit.py`, `github.py`):** **PASS** — Private/loopback webhook & SIEM URLs rejected with `422`; malformed GitHub URLs rejected.
- **Security Scanners (`REQ-12`):** **PARTIAL PASS** — Secret, OWASP, License, STRIDE, CycloneDX SBOM, Legal Counsel (`REQ-65`), and `bandit` pass; `semgrep` and `trivy` CLI binaries are not installed locally.
- **Docker Sandbox (`REQ-09`):** **BLOCKED** — Unit tests pass, but live container execution could not be re-run because Docker Desktop daemon is offline post-restart.
- **Gmail Rotation (`REQ-39`):** **BLOCKED (Excluded)** — Intentionally excluded per owner (`UNASSIGNED-01`).
