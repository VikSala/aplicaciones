#!/usr/bin/env bash
# Quick online checks after upgrading; does not call or mutate Odoo.
set -euo pipefail
cd "$(dirname "$0")/.."
echo 'Estado de contenedores:'
docker compose ps
echo 'Comprobando API y PostgreSQL:'
docker compose exec -T api python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/ready', timeout=5).read(); print('API + DB: OK')"
echo 'Comprobando frontend:'
docker compose exec -T web node -e "fetch('http://127.0.0.1:3000/').then(r=>{if(!r.ok)throw Error('HTTP '+r.status);console.log('Next.js: OK')}).catch(e=>{console.error(e.message);process.exit(1)})"
echo 'Smoke test correcto. Prueba los tres controles y SMTP en el navegador.'
