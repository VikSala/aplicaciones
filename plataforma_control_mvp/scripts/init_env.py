#!/usr/bin/env python3
"""Generate local application secrets. Never overwrite existing .env."""
import base64
from pathlib import Path
import secrets

root = Path(__file__).resolve().parent.parent
path = root / '.env'
if path.exists():
    print('.env ya existe; no se ha modificado.')
    raise SystemExit(0)
password = secrets.token_urlsafe(40)
key = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
path.write_text(f'''# Generado localmente; no compartir ni subir al repositorio.
POSTGRES_PASSWORD={password}
ENCRYPTION_KEY={key}
ALLOWED_ODOO_HOSTS=141.253.197.145
ALLOW_INSECURE_ODOO_HTTP=false
SESSION_COOKIE_SECURE=false
SIGNUP_INVITE_CODE=
FRONTEND_PORT=3000
SYNC_INTERVAL_SECONDS=900
MAX_SYNC_RECORDS=100000
''', encoding='utf-8')
try:
    path.chmod(0o600)
except OSError:
    pass
print('.env creado con secretos aleatorios. Acceso HTTP externo Odoo BLOQUEADO por seguridad.')
