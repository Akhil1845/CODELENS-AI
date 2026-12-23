# DevOps and GitHub Module (`devops/`)

**Owner:** Member 8 — DevOps and GitHub

## Responsibilities
- Read-only Git & GitHub repository inspection and PR proposal preparation (`git/`, `github/`)
- Docker & Compose configuration inspection (`docker/`)
- Deployment provider adapters & approval-gated deployment plans (`deployment/`)
- CI/CD workflow inspection (`ci_cd/`)
- Playwright browser testing hooks (`browser_testing/`)
- Endpoint health monitoring, structured logging, and rollback proposals (`health/`, `monitoring/`, `logging/`, `rollback/`)

## Safety Rules
- Never deploy automatically to production.
- Never run destructive Git operations (`reset --hard`, `push --force`, branch deletion) without explicit human approval recorded in `approvals`.
