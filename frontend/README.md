# Frontend Module (`frontend/`)

**Owner:** Member 1 — Frontend

## Responsibilities
- React 18 + TypeScript (strict mode) + Vite + Tailwind CSS + Radix UI workspace
- TanStack Query + Axios API layer targeting `/api/v1/*`
- Dashboard, Project Import & Workspace, Intelligence, Code Analyzer, Debugger, Security QA, Testing, RAG Chatbot, Project Generator, Deployment & Settings modules
- Frontend unit and component tests via Vitest + React Testing Library

## Boundaries
- Communicates EXCLUSIVELY with FastAPI over HTTP (`/api/v1`).
- Must NEVER connect directly to PostgreSQL, Redis, ChromaDB, or LLM provider credentials.
