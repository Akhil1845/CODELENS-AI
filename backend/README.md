# Backend and Database Module (`backend/`)

**Owner:** Member 2 — Backend and Database

## Responsibilities
- Central FastAPI application (`/api/v1/`)
- Authentication, JWT issuing, and role-based authorization foundations
- User, organization, and project lifecycle management
- Central PostgreSQL 16 database via SQLAlchemy 2 and Alembic migrations
- Redis client and Celery background task coordination
- Safe file upload, archive extraction, and storage isolation
- Structured audit logging and domain exception handling
- Organization membership and project-scoped authorization
- Project lifecycle, persisted chat messages, and background-job status APIs

## Boundaries
- Other modules MUST NOT initialize separate FastAPI servers or independent databases.
- Engineering modules (`intelligence`, `agent_engine`, `knowledge_engine`, `code_engine`, `security_qa`, `devops`) are invoked by backend services and background jobs via `shared/contracts/module_interfaces.py`.

## Local backend startup (Windows PowerShell)

Run these commands from the repository root (the directory containing
`docker-compose.yml`). Requirements: Python 3.12+, Docker Desktop, and a working
Docker Compose CLI. Node.js is only needed if you also run the frontend.

### 1. Prepare Python and local configuration

Run the setup script once. It creates `.env` only if it does not already exist,
creates `.venv`, and installs backend and frontend dependencies:

```powershell
.\scripts\setup.ps1
```

Keep the generated values in `.env`; do not replace them with new values on
every startup. `.env` is local and must not be committed. Check that
`POSTGRES_PASSWORD` and `SECRET_KEY` are set. The setup script generates a
host database URL using port 5432. If that host port is occupied, set
`POSTGRES_PORT=5433` and make the port in `DATABASE_URL` match it. Compose maps
the host port to PostgreSQL's container port 5432. The currently verified
developer setup uses host port 5433; fresh setups use 5432 by default.

For the host-run API and worker to use the ChromaDB container, set:

```dotenv
CHROMA_HOST=localhost
CHROMA_PORT=8001
```

The Compose file publishes ChromaDB on host port 8001 by default. When running
the API and worker inside Compose, Compose sets `CHROMA_HOST=chromadb` for them.
Leaving `CHROMA_HOST` blank selects embedded persistent ChromaDB; it requires
the `chromadb` package to be installed. If ChromaDB cannot initialize, the
knowledge service falls back to in-memory vectors, which are lost on restart.

When `VITE_API_BASE_URL` points directly to the backend, `CORS_ORIGINS` must
include the frontend's exact browser origin, including hostname and port. The
provided `.env.example` covers the default Vite ports 5173 and 5174 for both
`localhost` and `127.0.0.1`. Restart the API after changing this setting.

### 2. Start PostgreSQL and Redis

```powershell
docker compose up -d postgres redis
docker compose ps
```

Wait until PostgreSQL and Redis report `healthy`. With the default blank
`CHROMA_HOST`, the API and worker use embedded persistent ChromaDB, so a separate
ChromaDB container is not needed. If you set `CHROMA_HOST=localhost` above, start
the container too:

```powershell
docker compose up -d chromadb
```

In that mode, wait until ChromaDB reports `Up` before starting the API and worker.
The PostgreSQL container initializes the database only on its first start.
Alembic, not manual SQL or `Base.metadata.create_all()`, manages the application
schema.

If `docker` is not on `PATH` in Windows PowerShell, use the Docker Desktop
executable directly:

```powershell
$DockerRoot = Join-Path $env:LOCALAPPDATA 'Programs\DockerDesktop\resources\bin'
& (Join-Path $DockerRoot 'docker.exe') compose ps
```

Use the same executable prefix for other `docker compose` commands.

### 3. Apply database migrations

```powershell
$env:PYTHONPATH = (Get-Location).Path
& .\.venv\Scripts\python.exe -m alembic -c backend\alembic.ini upgrade head
& .\.venv\Scripts\python.exe -m alembic -c backend\alembic.ini current
```

The `current` command should show the latest migration revision.

### 4. Start the API and Celery worker

Use two PowerShell windows, both opened at the repository root.

API window:

```powershell
$env:PYTHONPATH = (Get-Location).Path
& .\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --reload --host 127.0.0.1 --port 8000
```

Worker window:

```powershell
$env:PYTHONPATH = (Get-Location).Path
& .\.venv\Scripts\python.exe -m celery -A backend.app.jobs.celery_app:celery_app worker --pool=solo --loglevel=info
```

The API docs are at `http://127.0.0.1:8000/docs`; the v1 OpenAPI schema is at
`http://127.0.0.1:8000/api/v1/openapi.json`.

### 5. Verify the local backend

In another PowerShell window:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/v1/health
& .\.venv\Scripts\python.exe -m celery -A backend.app.jobs.celery_app:celery_app inspect ping --timeout=5
& .\.venv\Scripts\python.exe -m alembic -c backend\alembic.ini current
```

Health should report API, PostgreSQL, Redis, and vector store status. A vector
store using the in-memory fallback is reported as `degraded` because its indexes
do not survive restarts. Celery should return `pong`. For backend checks:

```powershell
& .\.venv\Scripts\python.exe -m ruff check backend
& .\.venv\Scripts\python.exe -m pytest -q
```

Stop the API and worker with `Ctrl+C` in their respective windows. Stop the
containers without deleting persisted data with:

```powershell
docker compose down
```

Do not use `docker compose down -v` unless you intentionally want to delete
PostgreSQL, Redis, and ChromaDB data volumes.

### Optional: run API and worker in Docker

```powershell
docker compose up -d --build postgres redis chromadb backend worker
docker compose logs -f migrate backend worker
docker compose exec backend python -m alembic -c backend/alembic.ini current
```

Compose waits for PostgreSQL and Redis, runs the `migrate` service, and then
starts the API and worker. This path builds the backend image and may take
longer than running the API and worker directly in the local `.venv`.

## Google Sign-In

Create an OAuth 2.0 **Web application** client in Google Cloud Console and add
the frontend's local origins (`http://localhost:5174` and
`http://127.0.0.1:5174`) as authorized JavaScript origins. Set
`GOOGLE_OAUTH_CLIENT_ID` in your local, untracked `.env` file and restart the
backend. This ID-token flow does not use a Google API key or client secret.
PostgreSQL migrations and Redis must be available; the migration adds the
unique Google subject identifier to users.

## Password reset email

The password-reset API uses SMTP over SSL (Gmail port 465 by default) and stores
short-lived, one-time reset tokens in Redis. It is disabled by default. After
rotating any credentials previously shared in chat, set `MAIL_ENABLED=true`,
configure `MAIL_HOST`, `MAIL_PORT`, `MAIL_USERNAME`, `MAIL_PASSWORD`, and
`MAIL_FROM` only in the ignored local `.env`, then restart the backend. Set
`PASSWORD_RESET_URL` to the frontend reset page; the frontend owner must wire
that page to `POST /api/v1/auth/password/reset`. The API contract documents
both request bodies. Delivery failures are logged without exposing account
existence through the forgot endpoint response.

`docker compose down` preserves database data. Avoid `docker compose down -v`
unless intentionally deleting all persisted database and service data. Back up
an existing database before applying migrations; do not use the initial
migration on a pre-existing, manually-created schema without reviewing and
baselining that schema first.
