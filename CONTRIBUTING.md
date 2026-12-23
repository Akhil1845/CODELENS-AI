# Contributing to CodeLens AI

Welcome to the 8-member CodeLens AI repository. Please read [DEVELOPMENT_RULES.md](docs/team/DEVELOPMENT_RULES.md) and [MEMBER_RESPONSIBILITIES.md](docs/team/MEMBER_RESPONSIBILITIES.md) before opening a pull request.

## Branch Naming Conventions

Use your module prefix on every feature branch:

- `feature/frontend-<topic>` (Member 1 — `frontend/`)
- `feature/backend-<topic>` (Member 2 — `backend/`)
- `feature/intelligence-<topic>` (Member 3 — `intelligence/`)
- `feature/agents-<topic>` (Member 4 — `agent_engine/`)
- `feature/rag-<topic>` (Member 5 — `knowledge_engine/`)
- `feature/code-engine-<topic>` (Member 6 — `code_engine/`)
- `feature/security-<topic>` (Member 7 — `security_qa/`)
- `feature/devops-<topic>` (Member 8 — `devops/`)

## Verification Before Opening a PR

1. Run Python linter and test suite:
   ```powershell
   pytest -q
   ruff check .
   ```
2. Run Frontend typecheck, tests, and build:
   ```powershell
   cd frontend
   npm run lint
   npm test
   npm run build
   ```
3. Fill out every section of `.github/PULL_REQUEST_TEMPLATE/pull_request_template.md`.
