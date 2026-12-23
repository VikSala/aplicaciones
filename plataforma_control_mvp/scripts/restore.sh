#!/usr/bin/env bash
# Deliberately destructive: requires explicit confirmation and a pg_restore archive.
set -euo pipefail
cd "$(dirname "$0")/.."
file="${1:-}"
if [[ -z "$file" || ! -f "$file" ]]; then
  echo 'Uso: bash scripts/restore.sh ruta/al/respaldo.dump' >&2; exit 2
fi
if [[ "${CONFIRM_RESTORE:-}" != "RESTAURAR" ]]; then
  echo 'La restauración REEMPLAZA los datos actuales de la plataforma.' >&2
  echo 'Ejecuta con CONFIRM_RESTORE=RESTAURAR para confirmar.' >&2
  exit 2
fi
if ! docker compose exec -T db pg_restore --list < "$file" > /dev/null; then
  echo 'ERROR: respaldo inválido para pg_restore.' >&2; exit 2
fi
# Stop app writers, not the PostgreSQL service or its named data volume.
docker compose stop api worker web
result=0
docker compose exec -T db pg_restore -U control -d control --clean --if-exists --no-owner --no-acl --exit-on-error < "$file" || result=$?
docker compose up -d api worker web
if [[ "$result" -ne 0 ]]; then
  echo 'ERROR: restauración incompleta; revisa PostgreSQL antes de usar la aplicación.' >&2
  exit "$result"
fi
echo 'Restauración completada. Confirma el acceso y las conexiones Odoo.'
