#!/usr/bin/env bash
set -euo pipefail

BACKUP_DIR="${BACKUP_DIR:-./backups/postgres}"
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-14}"
POSTGRES_DB="${POSTGRES_DB:-codelens}"
POSTGRES_USER="${POSTGRES_USER:-codelens}"
COMPOSE_SERVICE="${COMPOSE_SERVICE:-postgres}"

mkdir -p "$BACKUP_DIR"
STAMP="$(date -u +%Y%m%d_%H%M%S)"
OUT_FILE="${BACKUP_DIR}/codelens_${POSTGRES_DB}_${STAMP}.dump"

docker compose exec -T "$COMPOSE_SERVICE" pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc > "$OUT_FILE"
test -s "$OUT_FILE"

if [ "$RETENTION_DAYS" -gt 0 ]; then
  find "$BACKUP_DIR" -type f -name "codelens_${POSTGRES_DB}_*.dump" -mtime "+${RETENTION_DAYS}" -delete
fi

echo "Backup completed: $OUT_FILE"
