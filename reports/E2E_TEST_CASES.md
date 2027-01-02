# CodeLens AI — End-to-End Test Cases Register

**Run Date:** 2026-12-28  
**Targets:** Frontend `http://localhost:5173/` & Backend `http://127.0.0.1:8000/api/v1`

## A. Browser End-to-End Test Cases (Playwright)

| Test ID | Phase | Module | Scenario | Expected | Actual | Status |
|---|---|---|---|---|---|---|
| E2E-UI-01 | Phase 2 | Frontend | Initial landing page load (`http://localhost:5173/`) | HTTP 200, 0 console/network errors | Rendered cleanly, 0 console errors, 0 failed requests | PASS |
| E2E-UI-02 | Phase 2 | Frontend | Empty Sign-in form validation | Inline email/password errors | `Email is required.` and `Password is required.` shown | PASS |
| E2E-UI-03 | Phase 2 | Frontend | Create account `PasswordStrengthBar` | `Weak` for `abc`, `Strong` for `E2E_StrongPass123!` | Updated `Weak` -> `Strong` | PASS |
| E2E-UI-04 | Phase 2 | Frontend | Forgot password request | `POST /auth/password/forgot` -> `202` | Returned `202` and confirmation banner | PASS |
| E2E-UI-05 | Phase 2 | Frontend | Register isolated user & land on `/dashboard` | `201` + redirect to `/dashboard` | Signed in as `E2E Browser User`, all 4 health services green | PASS |
| E2E-UI-06 | Phase 2 | Frontend | Navigate all 9 sidebar pages | All routes render with 0 HTTP 4xx/5xx | Dashboard, Projects, Orgs, Vault, Approvals, Agents, Generator, Settings, Profile all loaded | PASS |
| E2E-UI-07 | Phase 2 | Frontend | Light/Dark theme toggle & reload persistence | Theme + session persist on reload | `class="dark"` & user session persisted across `/profile` reload | PASS |
| E2E-UI-08 | Phase 2 | Frontend | Sign out | Session cleared, return to `/` | Returned to signed-out landing page | PASS |

## B. Live API & Cross-Module Test Cases

| Test ID | Phase | Module | Scenario | Expected | Actual | Status |
|---|---|---|---|---|---|---|
| E2E-AUTH-01 | Phase 3 | Auth | Register isolated user A | `201` + JWT | `201` (`180.2 ms`) | PASS |
| E2E-AUTH-02 | Phase 3 | Auth | Duplicate email registration | `409`/`422` rejected | `422` validation error | PASS |
| E2E-AUTH-03 | Phase 3 | Auth | Incorrect password login | `401`/`403` rejected | `403` | PASS |
| E2E-AUTH-04 | Phase 3 | Auth | Login with `remember_me=true` | `200` + 30-day JWT | `200` (`124.4 ms`) | PASS |
| E2E-AUTH-05 | Phase 3 | Auth | Unauthenticated `/users/me` | `401` | `401` | PASS |
| E2E-AUTH-06 | Phase 3 | Auth | Logout revokes JWT in Redis | `200` logout, `401` reuse | `logout=200`, `reuse=401` | PASS |
| E2E-AUTH-07 | Phase 3 | Auth | Password forgot & invalid reset token | `202` forgot, `400`/`403`/`422` reset | `forgot=202`, `bad_reset=422` | PASS |
| E2E-ORG-01 | Phase 4 | Organizations | Org creation & non-member isolation | `201` create, `403`/`404` non-member | `create=201`, `non_member=404` | PASS |
| E2E-ORG-02 | Phase 4 | Organizations | Add member with `viewer` role | `201` member added | `201` | PASS |
| E2E-PROJ-01 | Phase 5 | Projects | Create, cross-tenant User C isolation & invalid ID | `201`, `404`, `404` | `create=201`, `iso=404`, `invalid=404` (`56.6 ms`) | PASS |
| E2E-PROJ-02 | Phase 5 | Projects | Upload ZIP & list files | `200` upload & `4` files | `upload=200`, `files=4` | PASS |
| E2E-PROJ-03 | Phase 5 | Projects | Update project metadata | `200` | `200` | PASS |
| E2E-PROJ-DEL | Phase 5 | Projects | Delete project with confirmation | `200` | `200` | PASS |
| E2E-GH-01 | Phase 6 | GitHub | Invalid URL rejection & public repo inspect | `400`/`422` bad URL, `200` public | `bad=200`, `pub=200` | FAIL |
| E2E-INTEL-01 | Phase 7 | Intelligence | Analyze uploaded FastAPI/OpenAI/ChromaDB ZIP | `200` languages & findings | `200`, `1` language, `6` findings (`195.2 ms`) | PASS |
| E2E-AGENT-01 | Phase 8 | Agent Engine | Registry, models & `project_analysis` run | `200` all | `14` agents, `models=200`, `run=200` (`2106.3 ms`) | PASS |
| E2E-GEN-01 | Phase 9 | Generator | Generate artifact from `templateId` | Full NL app gen (currently template-only) | `200` single TS wrapper file | PARTIAL |
| E2E-CODE-PYTHON | Phase 10 | Code Engine | Sandboxed Python execution | `stdout` contains `10` | Timed out at `15429.0 ms` (`exit=None`) | FAIL |
| E2E-CODE-JAVASCRIPT | Phase 10 | Code Engine | Sandboxed JS execution | `stdout` contains `42` | Timed out at `15429.2 ms` (`exit=None`) | FAIL |
| E2E-CODE-C | Phase 10 | Code Engine | Sandboxed C execution | `stdout` contains `c-ok` | Timed out at `15397.1 ms` (`exit=None`) | FAIL |
| E2E-CODE-CPP | Phase 10 | Code Engine | Sandboxed C++ execution | `stdout` contains `cpp-ok` | Timed out at `15681.3 ms` (`exit=None`) | FAIL |
| E2E-CODE-JAVA | Phase 10 | Code Engine | Sandboxed Java execution | `stdout` contains `java-ok` | Timed out at `15748.3 ms` (`exit=None`) | FAIL |
| E2E-CODE-TIMEOUT | Phase 10 | Code Engine | Infinite loop 2s timeout | `blocked` | `200`, `status=blocked` (`Execution timed out after 2s.`) | PASS |
| E2E-CODE-TRACE | Phase 10 | Code Engine | Python Two-Sum step tracing | `200` with trace steps | `200`, `19` steps | PASS |
| E2E-DBG-REPRO | Phase 10 | Debugging | Isolated bug reproduction | `200` with reproduced trace | `200` | PASS |
| E2E-SEC-01 | Phase 11 | Security QA | Secret/OWASP/Prompt-Injection & SBOM | `200` + findings + SBOM | `scan=200` (`4` findings), `sbom=200` (`5` components) (`1620.3 ms`) | PASS |
| E2E-VAULT-01 | Phase 12 | Vault | Create, mask, isolate, rotate, revoke, delete | All pass, no plaintext leak | `create=201`, `masked=True`, `iso=404`, `rot=200`, `rev=200`, `del=204` | PASS |
| E2E-GOV-01 | Phase 13 | Governance | Approvals, Quotas, Audit & CSV export | All `200`/`201` | `app=201`, `approve=200`, `quotas=200`, `audit=200`, `csv=200` | PASS |
| E2E-DEVOPS-01 | Phase 14 | DevOps | Detect, Dockerfile gen & SSRF loopback block | `200`, `200`, `blocked` | `detect=200`, `docker=200`, `ssrf=blocked` | PASS |
| E2E-RAG-01 | Phase 15 | RAG & Chat | Ingest, retrieve & Ollama `llama3.2:3b` chat | `200` + cited answer | `200`, `5` citations (`30668.1 ms`) | PASS |
| E2E-JOB-01 | Phase 16 | Background Jobs | Celery `POST /jobs/index` completion | `202` -> `completed` | `dispatch=202`, stayed `queued` | FAIL |
| E2E-FAIL-01 | Phase 17 | Resilience | Corrupted ZIP upload rejected | `400`/`422` without crash | `422` | PASS |
| E2E-PERF-01 | Phase 18 | Performance | 20 concurrent `/health` requests | `20/20` HTTP 200 | `20/20` HTTP 200 in `456.8 ms` | PASS |
