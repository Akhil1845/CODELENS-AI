# Deployment Guide

CodeLens AI enforces **human-in-the-loop approval** before any production deployment or destructive Git operation.

## Containerized Local Stack

```powershell
docker compose up --build -d
```

Optional local Ollama container profile:

```powershell
docker compose --profile ollama up -d
```

## Production Readiness Checklist

- Replace `SECRET_KEY` and `POSTGRES_PASSWORD` with strong generated secrets.
- Configure HTTPS termination and narrow `CORS_ORIGINS`.
- Verify Alembic migrations (`alembic -c backend/alembic.ini upgrade head`).
- Ensure Docker sandbox worker isolation is active before enabling code execution endpoints.
