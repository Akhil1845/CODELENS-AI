#!/usr/bin/env bash
set -euo pipefail

BACKUP_FILE="${1:?Usage: restore_postgres.sh <backup_file.dump>}"
POSTGRES_DB="${POSTGRES_DB:-codelens}"
POSTGRES_USER="${POSTGRES_USER:-codelens}"
COMPOSE_SERVICE="${COMPOSE_SERVICE:-postgres}"

test -f "$BACKUP_FILE"
docker compose exec -T "$COMPOSE_SERVICE" pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --no-owner --no-privileges < "$BACKUP_FILE"
echo "Restore completed into ${POSTGRES_DB}"
