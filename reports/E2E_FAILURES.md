# CodeLens AI — E2E Failures & Root-Cause Analysis

## 1. Failed Test Cases

### FAIL-001: Celery Background Jobs Remain `queued` (`E2E-JOB-01`)
- **Module:** Background Jobs / Celery (`backend/app/jobs/`)
- **Test Scenario:** Dispatch `POST /api/v1/jobs/index` and poll `GET /api/v1/jobs/{job_id}` with a live Celery worker connected to Redis (`redis://localhost:6379/1`).
- **Expected Result:** `202 Accepted` followed by `status: "completed"`.
- **Actual Result:** Dispatched `202 Accepted`, but `GET /api/v1/jobs/{job_id}` remained `"queued"` after 15 seconds.
- **Evidence (Celery Worker Startup Output):** `[tasks]` list was empty when running `celery -A backend.app.jobs.celery_app:celery_app worker --pool=solo --loglevel=info`.
- **Exact File & Line:** [celery_app.py](file:///d:/CODELENS%20RECHARGED/backend/app/jobs/celery_app.py#L11-L15) — `Celery("codelens_worker", broker=..., backend=...)` omits `include=["backend.app.jobs.tasks"]` (or `autodiscover_tasks`).
- **Severity:** **High**
- **Recommended Fix:** Add `include=["backend.app.jobs.tasks"]` to `Celery(...)` in `backend/app/jobs/celery_app.py` and re-test `POST /api/v1/jobs/index`.

### FAIL-002: Docker Sandbox Multi-Language Execution Times Out at 15s (`E2E-CODE-PYTHON`, `JAVASCRIPT`, `C`, `CPP`, `JAVA`)
- **Module:** Code Execution Engine (`code_engine/sandbox/docker_runner.py`)
- **Test Scenario:** Execute simple valid programs in Python, JavaScript, C, C++, and Java via `POST /api/v1/code/execute`.
- **Expected Result:** `stdout` contains expected program output and `exit_code == 0`.
- **Actual Result:** All 5 requests returned `status: "blocked"`, `exit_code: null`, `stdout: ""`, `error_message: "Execution timed out after 15s."` (~15.4–15.7s each).
- **Evidence (`docker images` vs `LANGUAGE_ADAPTERS`):**
  - Local Docker cache contains `codelens-sandbox:latest` and `eclipse-temurin:21-jdk`.
  - [docker_runner.py](file:///d:/CODELENS%20RECHARGED/code_engine/sandbox/docker_runner.py#L28-L60) requests `python:3.12-slim`, `node:20-alpine`, `eclipse-temurin:21-jdk-alpine`, and `gcc:14-bookworm`, causing `docker run` to attempt an on-demand image pull inside the 15s execution timeout.
- **Severity:** **High**
- **Recommended Fix:** Pre-pull the configured sandbox images during setup (`scripts/setup.ps1` / deployment provisioning) or align `LANGUAGE_ADAPTERS` / `SANDBOX_DOCKER_IMAGE` with pre-built local images (`codelens-sandbox:latest`, `eclipse-temurin:21-jdk`), and fail fast if an image is missing locally rather than pulling inside a user's execution timeout.

### FAIL-003: GitHub Inspect Returns HTTP 200 on Malformed Repository URL (`E2E-GH-01`)
- **Module:** GitHub Integration (`backend/app/api/v1/endpoints/github.py`)
- **Test Scenario:** `POST /api/v1/github/inspect` with `repo_url: "not-a-valid-url"`.
- **Expected Result:** HTTP `400` or `422` validation error.
- **Actual Result:** Returned HTTP `200` (structured error/invalid status inside JSON rather than an HTTP 4xx status).
- **Severity:** **Low**
- **Recommended Fix:** Validate GitHub URL format via Pydantic validator on the request schema so malformed URLs return `422 Unprocessable Entity`.

---

## 2. Partial Features & Non-Blocking UI Observations

- **PARTIAL-001 (`E2E-GEN-01` — Generator):** `POST /api/v1/generator` ([generator.py](file:///d:/CODELENS%20RECHARGED/backend/app/api/v1/endpoints/generator.py#L26-L73)) generates single-file templates by `templateId`, not full natural-language multi-file runnable applications.
- **UI-OBS-01 (Auth Hydration Flash):** Reloading `/profile` briefly flashes `"You are signed out"` before `fetchCurrentUser()` settles.
- **UI-OBS-02 (Dark Mode Button Contrast):** Some utility buttons (`Switch to light theme`, `Search projects...`) retain light-gray backgrounds in dark mode.
- **UI-OBS-03 (Auth Tab State):** Switching between `Create account` and `Sign in` retains previously entered password text in `Create account`.
