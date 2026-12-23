# Code Engine Module (`code_engine/`)

**Owner:** Member 6 — Code Engine

## Responsibilities
- Python AST parsing and symbol/complexity extraction (`ast/`)
- Static code quality and duplicate block analysis (`analyzer/`)
- Actionable code review and refactoring recommendations (`code_review/`, `refactoring/`)
- Stack trace parsing (`debugger/`, `traces/`)
- Isolated Docker sandboxed execution (`sandbox/`, `execution/`)

## Safety Rules
- Untrusted repository or user code MUST ONLY execute inside an isolated Docker sandbox (`--network none`, memory/CPU/timeout limits).
- If Docker is unavailable, execution returns `status=blocked` and `executed=False` rather than running untrusted code on the host.
