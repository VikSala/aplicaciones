"""Offline production contract tests; no network or Docker daemon required."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def load_check():
    spec = importlib.util.spec_from_file_location('check_config', ROOT / 'scripts' / 'check_config.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_config_validation_does_not_echo_or_leak_secrets():
    mod = load_check()
    password = 'complex!@password'
    import base64
    key = base64.urlsafe_b64encode(b'x'*32).decode()
    values = {'POSTGRES_PASSWORD': password, 'ENCRYPTION_KEY': key,
              'ALLOWED_ODOO_HOSTS': 'optimaluz.com', 'CONTROL_DOMAIN': 'control.empresa.es',
              'SESSION_COOKIE_SECURE': 'true'}
    assert mod.check(values, production=True) == ([], [])
    missing = dict(values, SESSION_COOKIE_SECURE='false')
    errors, _ = mod.check(missing, production=True)
    assert 'SESSION_COOKIE_SECURE=true' in errors[0]
    assert password not in str(errors)
    insecure = dict(values, SMTP_HOST='smtp.example.com', SMTP_STARTTLS='false', SMTP_SSL='false')
    assert any('SMTP' in e for e in mod.check(insecure, production=True)[0])


def test_https_compose_is_explicit_opt_in():
    base = (ROOT / 'docker-compose.yml').read_text()
    https = (ROOT / 'docker-compose.https.yml').read_text()
    assert 'caddy:' not in base
    assert 'caddy:' in https and 'CONTROL_DOMAIN' in https
    assert 'SESSION_COOKIE_SECURE' in base


def test_backup_and_restore_have_safety_guards():
    backup = (ROOT / 'scripts' / 'backup.sh').read_text()
    restore = (ROOT / 'scripts' / 'restore.sh').read_text()
    assert 'pg_dump' in backup and '.partial' in backup
    assert 'CONFIRM_RESTORE' in restore and '--exit-on-error' in restore
    assert 'docker compose stop api worker web' in restore
    assert 'down -v' not in backup + restore
