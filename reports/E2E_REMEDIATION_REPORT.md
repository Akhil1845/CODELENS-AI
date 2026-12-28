# CodeLens AI — E2E Failure Remediation & Regression Report

**Date:** 2026-12-28  
**Branch:** `feature/security-testing`  
**Verification Environment:** Windows 11, Python 3.12 (`.venv`), FastAPI (`127.0.0.1:8000/api/v1`), Vite (`localhost:5173`), PostgreSQL 16 (`localhost:5433`, Alembic `20261227_0002`), Redis 7 (`localhost:6379`), Celery (`--pool=solo`), Docker Desktop (`python:3.12-slim`, `node:20-alpine`, `eclipse-temurin:21-jdk-alpine`, `gcc:14-bookworm`), ChromaDB (`chromadb_persistent`), Ollama (`llama3.2:3b`).

---

## 1. Original Failures & Root Causes

| ID | Original Failure | Root Cause |
|---|---|---|
| `E2E-JOB-01` | `POST /api/v1/jobs/index` stayed `queued` indefinitely even with Celery worker running. | [celery_app.py](file:///d:/CODELENS%20RECHARGED/backend/app/jobs/celery_app.py#L11-L16) initialized `Celery(...)` without `include=["backend.app.jobs.tasks"]`, leaving the worker's task registry empty. |
| `E2E-CODE-PYTHON`, `JAVASCRIPT`, `C`, `CPP`, `JAVA` | All 5 `POST /api/v1/code/execute` runs timed out at 15s (`status: "blocked"`). | [docker_runner.py](file:///d:/CODELENS%20RECHARGED/code_engine/sandbox/docker_runner.py) invoked `docker run` directly on uncached images (`python:3.12-slim`, `node:20-alpine`, `eclipse-temurin:21-jdk-alpine`, `gcc:14-bookworm`), triggering on-demand image pulls inside the 15s execution timeout. Additionally, C/C++ mounted `/tmp` with `noexec`, which blocks running compiled `/tmp/a.out` binaries. |
| `E2E-GH-01` | `POST /api/v1/github/inspect` returned HTTP `200` for `repo_url: "not-a-valid-url"` instead of `422`. | [api.py](file:///d:/CODELENS%20RECHARGED/backend/app/schemas/api.py#L244-L281) (`GitHubInspectRequest`) did not declare or validate `repo_url`, so Pydantic ignored unknown fields and proceeded to workspace inspection. |
| `E2E-GEN-01` | `POST /api/v1/generator` only generated single-file `templateId` snippets. | No multi-file project builder or sandbox build/test verification endpoint existed on `/api/v1/generator`. |

---

## 2. Files Modified & Created

- **Modified:**
  - [celery_app.py](file:///d:/CODELENS%20RECHARGED/backend/app/jobs/celery_app.py) — Added `include=["backend.app.jobs.tasks"]`.
  - [config.py](file:///d:/CODELENS%20RECHARGED/backend/app/core/config.py) — Added `sandbox_image_pull_timeout_seconds` (`180`) and `sandbox_auto_pull_missing_images` (`True`).
  - [docker_runner.py](file:///d:/CODELENS%20RECHARGED/code_engine/sandbox/docker_runner.py) — Added `ensure_image(...)` separating `docker image inspect` and `docker pull` timeout from execution timeout, added `tmpfs_exec` for C/C++ compiled binaries while preserving `--read-only --cap-drop=ALL --security-opt=no-new-privileges --network=none --pids-limit=64`, and added `docker rm -f <container_name>` cleanup on timeout.
  - [scripts/setup.ps1](file:///d:/CODELENS%20RECHARGED/scripts/setup.ps1) — Added pre-pulling for `python:3.12-slim`, `node:20-alpine`, `eclipse-temurin:21-jdk-alpine`, and `gcc:14-bookworm` when Docker is running.
  - [api.py](file:///d:/CODELENS%20RECHARGED/backend/app/schemas/api.py) — Added strict `repo_url` validation (`https://github.com/<owner>/<repo>`, no embedded credentials, no query/fragment, no `..`) to `GitHubInspectRequest`.
  - [generator.py](file:///d:/CODELENS%20RECHARGED/backend/app/api/v1/endpoints/generator.py) — Added `POST /api/v1/generator/project` while preserving `POST /api/v1/generator`.
  - [api.ts](file:///d:/CODELENS%20RECHARGED/frontend/src/stitch/services/api.ts) & [GeneratorPage.tsx](file:///d:/CODELENS%20RECHARGED/frontend/src/pages/GeneratorPage.tsx) — Added `generateProject(...)` and Multi-File Project mode with sandbox verification display.
- **Created:**
  - [project_builder.py](file:///d:/CODELENS%20RECHARGED/code_engine/generator/project_builder.py) & [__init__.py](file:///d:/CODELENS%20RECHARGED/code_engine/generator/__init__.py) — Multi-file Python (FastAPI) and Node.js project generator with `safe_resolve_path` path checks and `DockerSandboxRunner` verification.
  - [test_e2e_remediations.py](file:///d:/CODELENS%20RECHARGED/backend/tests/test_e2e_remediations.py) — 5 unit/regression tests covering Celery task registration, strict GitHub URL validation, Docker C/C++ `tmpfs_exec` & `ensure_image`, and multi-file generator output.

---

## 3. Before-and-After Results

| Check / Suite | Before Remediation | After Remediation |
|---|---|---|
| Live E2E Suite (`41` total: `8` browser + `33` API/integration) | `33` passed, `7` failed, `1` partial (`E2E-GEN-01`) | **`41` passed, `0` failed, `0` blocked, `0` skipped** |
| `E2E-JOB-01` (Celery `/jobs/index`) | `dispatch=202`, stayed `queued` | `dispatch=202`, `final_status=completed` |
| `E2E-CODE-PYTHON/JAVASCRIPT/C/CPP/JAVA` | All 5 timed out at 15s (`exit=None`) | All 5 `status=200, exit=0` (`10`, `42`, `c-ok`, `cpp-ok`, `java-ok`) |
| `E2E-GH-01` (`/github/inspect`) | `bad=200, pub=200` | `bad=422, pub=200` |
| `E2E-GEN-01` (`/generator` + `/generator/project`) | Single-file template only | `tpl=200, proj=200, files=11, verified=True, exit=0` |
| Backend `ruff check .` | `All checks passed!` | `All checks passed!` |
| Backend `pytest -q` | `181 passed, 1 skipped` | **`186 passed, 1 skipped`** (in `244.25s`) |
| Frontend `tsc --noEmit && vite build` | Passed | **Passed** (`dist/` built cleanly) |
| Frontend `npx vitest run` | `8 passed (8)` | **`8 passed (8)`** (`2` test files) |

---

## 4. Security Implications & Remaining Incomplete Features

- **Security Verification:**
  - `DockerSandboxRunner` retains `--read-only`, `--cap-drop=ALL`, `--security-opt=no-new-privileges`, `--pids-limit=64`, `--network=none`, memory/CPU caps, and explicit `docker rm -f` cleanup on timeout. C/C++ enable `exec` only on the ephemeral `/tmp` tmpfs (`nosuid,nodev,size=64m`) without relaxing host or network isolation.
  - `GitHubInspectRequest.repo_url` rejects non-HTTPS schemes, embedded credentials, non-`github.com` hosts, query/fragment parameters, and `..` traversal before any network call.
  - Generated project files are written inside `tempfile.TemporaryDirectory` via `safe_resolve_path` and executed strictly inside `DockerSandboxRunner`.
- **Remaining Incomplete Features (Non-blocking for this remediation):**
  - `bandit`, `semgrep`, and `trivy` CLI binaries are not installed in the local `.venv` (reported cleanly via `scanners_unavailable` while built-in secret, OWASP, prompt-injection, license, STRIDE, and SBOM scanners pass).
  - Step-by-step tracing (`/api/v1/code/trace`) supports Python and JavaScript; Java/C/C++ return `NOT_IMPLEMENTED` for step tracing (full execution works).
  - Multi-file generator currently targets `python-fastapi` and `node-express` stacks with in-memory/SQLite-ready scaffolding rather than arbitrary LLM-synthesized frameworks.

---

## 5. Final Metrics

- **Total tests executed:** `41` live E2E (`8` browser + `33` API/integration) + `187` pytest (`186` passed, `1` skipped) + `8` Vitest (`8` passed)
- **Passed tests:** `41/41` live E2E, `186/186` non-skipped pytest, `8/8` Vitest
- **Failed tests:** `0`
- **Blocked tests:** `0`
- **Skipped tests:** `1` (environment-dependent pytest case)
- **Regressions discovered:** `0`
