# CodeLens AI — Phase 3: Encrypted Credential Storage Report

**Branch:** `Development` (uncommitted working tree; not committed or pushed per Phase 3 instructions)  
**Architecture Selected:** **Option B** — Encrypted PostgreSQL storage for both system-owned Gmail SMTP credentials (`system_smtp_credentials`) and user/project/organization API credentials (`vault_credentials`), using AES-256-GCM with a separately protected `VAULT_MASTER_KEY` (plus Windows DPAPI / AES-256-GCM `.env` encryption support).

---

## 1. Existing Credential Architecture
- **User/Project/Org Vault:** `VaultCredential` (`backend/app/models/entities.py`), `VaultService` (`backend/app/vault/service.py`), `backend/app/vault/crypto.py`, and `/api/v1/vault` (`backend/app/api/v1/endpoints/vault.py`) already existed with AES-256-GCM encryption, RBAC, rotation, revocation, and audit logging.
- **Gmail SMTP:** `backend/app/auth/email.py` previously read `MAIL_USERNAME` and `MAIL_PASSWORD` solely from `Settings` (`.env`).

## 2. Credential Exposure Findings
- Local `.env` previously held a plaintext `MAIL_PASSWORD` (already rotated/encrypted locally with Windows DPAPI `dpapi:...` in Phase 2 follow-up, and `.env` is excluded by `.gitignore` and untracked by Git).
- `VaultCredential` had no system-owned Gmail SMTP table/service, no `VAULT_MASTER_KEY` key-ring versioning for master-key rotation, no backend-side `/vault/{id}/test` endpoint, and no centralized `logging.Filter` secret redactor.

## 3. Existing Vault Implementation Assessment
- **Status:** **VERIFIED** (reused and extended without duplication).
- Reused `encrypt_secret`, `decrypt_secret`, `mask_secret`, `fingerprint_secret`, `VaultService`, `AuditService`, and `VaultPage.tsx`.

## 4. Encryption Algorithm and Data Format
- **Algorithm:** **AES-256-GCM** (`cryptography.hazmat.primitives.ciphers.aead.AESGCM`) with HKDF-SHA256 256-bit key derivation (`_derive_aes_key`).
- **Nonce:** 12-byte cryptographically random `os.urandom(12)` per encryption.
- **AAD Binding:** `"{credential_id}:{key_version}"` for user/org/project credentials and `"system_smtp:{record_id}:{key_version}"` for system Gmail SMTP.
- **Envelope Format:** `v1:<urlsafe_base64_nonce>:<urlsafe_base64_ciphertext_and_tag>`.
- **Key Versioning:** `decrypt_with_key_ring` in `backend/app/vault/crypto.py` supports `vault_master_key_version` and `vault_previous_master_keys`.
- **Classification:** **VERIFIED** (automated tests in `backend/tests/test_phase3_encrypted_storage.py`).

## 5. Database Schema Changes
- Added `SystemSmtpCredential` (`system_smtp_credentials`) in `backend/app/models/entities.py` and exported in `backend/app/models/__init__.py`.
- Fields: `id`, `provider`, `sender_email` (unique), `smtp_host`, `smtp_port`, `use_ssl`, `use_starttls`, `encrypted_password`, `masked_password`, `secret_fingerprint`, `key_version`, `status`, `last_verified_at`, `last_rotated_at`, `updated_by`, `created_at`, `updated_at`.
- Separate from `vault_credentials` so ordinary users and org managers cannot query system Gmail credentials.
- **Classification:** **VERIFIED** in SQLite ORM test suite (`test_all_sqlalchemy_models_exported`: 28 models); **IMPLEMENTED BUT NOT LIVE-VERIFIED** against live PostgreSQL (Docker Postgres on port `5433` was offline).

## 6. Gmail Credential Migration Results
- Implemented `scripts/migrate_gmail_to_vault.py` covering Steps 1–8 (inspect without printing, encrypt with AES-256-GCM, verify decryption, optional `--verify-smtp` + `--test-recipient`, and `--finalize` only after live SMTP verification succeeds).
- **Classification:** **IMPLEMENTED BUT NOT LIVE-VERIFIED** — live PostgreSQL (`127.0.0.1:5433`) was offline during this run, so `migrate_gmail_to_vault.py` was not executed against a live Postgres container and `MAIL_PASSWORD` in local `.env` was preserved (DPAPI-encrypted) as required.

## 7. API Credential Encryption Results
- **Classification:** **VERIFIED** — All user/project/org credentials in `VaultService` are AES-256-GCM encrypted on creation and rotation, masked in API responses (`masked_value`), isolated by user/project/org RBAC, and testable internally via `POST /api/v1/vault/{credential_id}/test` without returning plaintext.

## 8. Master-Key Management
- `VAULT_MASTER_KEY` is loaded from environment/secret configuration outside PostgreSQL (`backend/app/core/config.py`), with `vault_master_key_version` and `vault_previous_master_keys` (`VAULT_PREVIOUS_MASTER_KEYS`).
- `VaultService.rotate_master_key` re-encrypts all active `VaultCredential` and `SystemSmtpCredential` rows inside one DB transaction and verifies decryption of every record before committing.
- **Classification:** **VERIFIED** (automated tests in `backend/tests/test_phase3_encrypted_storage.py`).

## 9. Credential Rotation Implementation
- **Gmail App Password Rotation:** `PUT /api/v1/vault/system/smtp` (`SystemSmtpService.configure_or_rotate`) supports `verify_smtp=True` to authenticate with Gmail SMTP before replacing the active DB record; failed verification preserves the existing active credential (`test_system_smtp_isolation_failed_rotation_and_db_email_delivery`).
- **User API Key Rotation:** `POST /api/v1/vault/{credential_id}/rotate` increments key version, re-encrypts, and updates `masked_value`.
- **Master-Key Rotation:** `VaultService.rotate_master_key` re-encrypts all active records and verifies each record before commit.
- **Classification:** **VERIFIED** (automated unit/integration tests).

## 10. Frontend Security Changes
- Updated `frontend/src/pages/VaultPage.tsx` and `frontend/src/stitch/services/api.ts`:
  - Added per-credential **Test** button (`POST /api/v1/vault/{id}/test`); no reveal button exists and no plaintext secrets are stored in React state, `localStorage`, or `sessionStorage`.
  - Added admin-only **System Gmail SMTP (Encrypted in PostgreSQL)** section to view masked status, rotate the Gmail App Password (with verify-before-activate toggle), and test SMTP.
- **Classification:** **VERIFIED** (`tsc --noEmit`, `vite build`, `vitest run`).

## 11. Log Redaction Implementation
- Added `backend/app/core/redaction.py` (`redact_secrets`, `SecretRedactingFilter`).
- Attached `SecretRedactingFilter` to root logger handlers in `backend/app/main.py` and applied `redact_secrets` in `backend/app/exceptions/handlers.py`.
- Redacts Bearer tokens, `Authorization` headers, cookies (`codelens_access_token`, `codelens_csrf`), `sk-...` / `AIza...` / `ghp_...` / `xoxb-...` keys, DB/Redis URL passwords, and PEM private keys.
- **Classification:** **VERIFIED** (`test_secret_redaction_strips_sensitive_values`).

## 12. Backup and Recovery Procedures
1. **Backups (`pg_dump`):** PostgreSQL backups (`scripts/backup_postgres.py` / `pg_dump`) contain only AES-256-GCM ciphertext (`encrypted_value`, `encrypted_password`), never plaintext secrets.
2. **Recovery:** Restore PostgreSQL with `pg_restore`, supply the matching `VAULT_MASTER_KEY` (and `VAULT_PREVIOUS_MASTER_KEYS` if older key versions exist) via deployment secrets, and start the backend/Celery workers.
3. **Rollback on Master-Key Rotation:** Retain the previous master key in `VAULT_PREVIOUS_MASTER_KEYS` (e.g. `{"1": "<previous-key>"}`) until all records are verified on the new `VAULT_MASTER_KEY_VERSION`.
- **Classification:** **VERIFIED** (procedure documented; `pg_dump`/`pg_restore` not re-run in this offline-Postgres session).

## 13. Files Changed
- `backend/app/core/config.py`
- `backend/app/core/redaction.py` (new)
- `backend/app/exceptions/handlers.py`
- `backend/app/main.py`
- `backend/app/models/entities.py`
- `backend/app/models/__init__.py`
- `backend/app/vault/crypto.py`
- `backend/app/vault/service.py`
- `backend/app/vault/system_smtp.py` (new)
- `backend/app/auth/email.py`
- `backend/app/api/v1/endpoints/auth.py`
- `backend/app/api/v1/endpoints/vault.py`
- `backend/migrations/versions/20261229_0001_system_smtp_credentials.py` (new)
- `backend/tests/test_api_and_db.py`
- `backend/tests/test_phase3_encrypted_storage.py` (new)
- `frontend/src/pages/VaultPage.tsx`
- `frontend/src/stitch/services/api.ts`
- `scripts/migrate_gmail_to_vault.py` (new)

## 14. Database Migrations
- `backend/migrations/versions/20261229_0001_system_smtp_credentials.py` (`down_revision = "20261228_0002"`).
- **Classification:** **IMPLEMENTED BUT NOT LIVE-VERIFIED** (live PostgreSQL on `5433` was offline; schema verified via SQLite `Base.metadata.create_all` in `pytest`).

## 15. Backend Test Results
- `.\.venv\Scripts\python.exe -m ruff check .`: **VERIFIED** (`All checks passed!`).
- `.\.venv\Scripts\python.exe -m pytest -q`: **VERIFIED (SQLite + Mocked SMTP)** — **238 passed, 3 skipped**, 0 failed (5m 44s).

## 16. Frontend Test Results
- `npx tsc --noEmit && npm run build`: **VERIFIED** (1,742 modules built).
- `npx vitest run`: **VERIFIED** (**4 test files passed, 13 tests passed**).

## 17. VS Code Extension Test Results
- `npm run typecheck && npm test`: **VERIFIED** (**2 passed**, 0 failed).

## 18. Live Gmail SMTP Verification
- **Classification:** **IMPLEMENTED BUT NOT LIVE-VERIFIED** (mocked `smtplib.SMTP_SSL` passed in `pytest`; live Gmail SMTP login + controlled email send requires running Postgres + `scripts/migrate_gmail_to_vault.py --verify-smtp --test-recipient <email>`).

## 19. Forgot Password Verification
- **Classification:** **IMPLEMENTED BUT NOT LIVE-VERIFIED** (`send_password_reset_email` verified with encrypted DB `SystemSmtpCredential` under mocked `smtplib.SMTP_SSL`; live end-to-end Gmail delivery requires live Postgres + Gmail SMTP).

## 20. Remaining Manual Actions
1. **MANUAL ACTION REQUIRED:** Rotate/revoke the old Gmail App Password in Google Account → Security → App passwords if not already done.
2. **MANUAL ACTION REQUIRED:** Start Docker Desktop / PostgreSQL (`docker compose up -d postgres redis`), run `alembic -c backend/alembic.ini upgrade head`, and run:
   ```powershell
   .\.venv\Scripts\python.exe scripts/migrate_gmail_to_vault.py --verify-smtp --test-recipient <your-test-email> --finalize
   ```
3. **MANUAL ACTION REQUIRED:** Trigger Forgot Password in the browser UI and confirm receipt of the reset email before committing/deploying.

## 21. Remaining Security Risks
- **Live Postgres & Celery Worker Restart:** Behavior against live PostgreSQL + Celery workers is **IMPLEMENTED BUT NOT LIVE-VERIFIED** until Docker Postgres/Redis are started.
- **Dev Fallback `VAULT_MASTER_KEY`:** In non-production mode when `VAULT_MASTER_KEY` is omitted from `.env`, `Settings` generates an ephemeral key per process; always set a persistent `VAULT_MASTER_KEY` in `.env` (and production secret manager) before storing long-lived encrypted credentials in PostgreSQL.
