#!/usr/bin/env python3
"""Offline deployment diagnostics. Does not echo secrets or connect to Odoo."""
import argparse
import base64
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def parse_env(path):
    values = {}
    if not path.is_file():
        return values
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, val = line.split('=', 1)
        val = val.strip().strip('"').strip("'")
        values[key.strip()] = val
    return values


def check(values, production=False):
    errors, warnings = [], []
    password = values.get('POSTGRES_PASSWORD', '')
    if not password or password.startswith('CAMBIAR_'):
        errors.append('POSTGRES_PASSWORD debe ser una contraseña real.')
    key = values.get('ENCRYPTION_KEY', '')
    try:
        decoded = base64.urlsafe_b64decode(key.encode())
        if len(decoded) != 32:
            raise ValueError('invalid')
    except Exception:
        errors.append('ENCRYPTION_KEY no es una clave Fernet válida (conserva la existente al actualizar).')
    if not values.get('ALLOWED_ODOO_HOSTS', '').strip():
        warnings.append('ALLOWED_ODOO_HOSTS está vacío: ninguna conexión a Odoo será autorizada.')
    if values.get('ALLOW_INSECURE_ODOO_HTTP', '').lower() in ('true', '1', 'yes'):
        warnings.append('ALLOW_INSECURE_ODOO_HTTP habilita el envío de credenciales sin TLS.')
    if values.get('SESSION_COOKIE_SECURE', '').lower() not in ('true', '1', 'yes'):
        if production:
            errors.append('En producción HTTPS debes configurar SESSION_COOKIE_SECURE=true.')
        else:
            warnings.append('SESSION_COOKIE_SECURE=false solo es adecuado para localhost con HTTP.')
    if production and not values.get('CONTROL_DOMAIN', '').strip():
        errors.append('Configura CONTROL_DOMAIN y su registro DNS para el perfil HTTPS.')
    if values.get('SMTP_HOST', '').strip() and values.get('SMTP_STARTTLS', 'true').lower() in ('false', '0') and values.get('SMTP_SSL', 'false').lower() in ('false', '0'):
        errors.append('SMTP debe usar STARTTLS o SSL.')
    return errors, warnings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--production', action='store_true', help='Exigir cookies seguras y CONTROL_DOMAIN')
    args = parser.parse_args()
    path = ROOT / '.env'
    if not path.exists():
        print('ERROR: No existe .env; copia tus secretos anteriores o ejecuta scripts/init_env.py en una instalación nueva.')
        return 1
    values = parse_env(path)
    values.update({key: val for key, val in os.environ.items() if key in values})
    errors, warnings = check(values, production=args.production)
    for item in errors:
        print('ERROR:', item)
    for item in warnings:
        print('AVISO:', item)
    if errors:
        return 1
    print('Configuración: OK (sin comprobar servicios externos).')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
