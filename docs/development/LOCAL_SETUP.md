# Local Development Setup (Windows & Linux/macOS)

## Windows PowerShell Setup

For the complete backend API, PostgreSQL, Redis, ChromaDB, Celery, migration,
verification, and troubleshooting steps, follow the
[Backend Startup and Database Guide](../../backend/README.md).

1. Ensure Python 3.12+ and Node.js 22+ are installed.
2. Run the automated setup script:
   ```powershell
   .\scripts\setup.ps1
   ```
3. Configure `.env` (copy from `.env.example`; cloud LLM keys are optional).
4. Start PostgreSQL 16, Redis 7, and ChromaDB via Docker Compose (if Docker Desktop is running):
   ```powershell
   docker compose up -d postgres redis chromadb
   ```
5. Run database migrations:
   ```powershell
   .\.venv\Scripts\python.exe -m alembic -c backend/alembic.ini upgrade head
   ```
6. Start Backend and Frontend:
   ```powershell
   .\scripts\dev.ps1
   ```
