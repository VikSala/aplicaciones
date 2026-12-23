#!/usr/bin/env bash
# No need to know database password; runs pg_dump inside the db container.
set -euo pipefail
cd "$(dirname "$0")/.."
if ! command -v docker >/dev/null 2>&1; then
  echo 'Docker no está disponible.' >&2; exit 1
fi
mkdir -p backups
stamp="$(date -u +%Y%m%d_%H%M%S)"
out="backups/plataforma_control_${stamp}.dump"
if ! docker compose exec -T db pg_dump -U control -d control -Fc > "${out}.partial"; then
  rm -f "${out}.partial"
  echo 'ERROR: la copia no se completó.' >&2; exit 1
fi
if [[ ! -s "${out}.partial" ]]; then
  rm -f "${out}.partial"
  echo 'ERROR: copia vacía.' >&2; exit 1
fi
mv "${out}.partial" "$out"
echo "Copia de seguridad creada: $out"
echo 'Guárdala en un lugar seguro separado del equipo. Guarda también el .env: contiene la clave de cifrado de conexiones Odoo.'
