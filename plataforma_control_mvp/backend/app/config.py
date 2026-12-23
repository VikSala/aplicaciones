from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "sqlite:///./control.db"
    # Docker provides DB_* separately so reserved characters in POSTGRES_PASSWORD are safe.
    db_host: str = ""
    db_port: int = 5432
    db_name: str = "control"
    db_user: str = "control"
    db_password: str = ""
    encryption_key: str = ""
    allowed_odoo_hosts: str = ""
    allow_insecure_odoo_http: bool = False
    session_cookie_secure: bool = True
    cookie_domain: str | None = None
    signup_invite_code: str = ""
    sync_interval_seconds: int = 900
    worker_poll_seconds: int = 5
    # Running sync jobs older than this are marked interrupted after a worker restart.
    sync_stale_seconds: int = 1800
    odoo_timeout_seconds: int = 25
    max_sync_records: int = 100000
    # E-Commerce: only scan a rolling, bounded sales window (never the entire Odoo history).
    ecommerce_months: int = 12
    ecommerce_max_orders: int = 5000
    ecommerce_max_lines: int = 20000
    # Optional outgoing mail: disabled until explicitly configured by the operator.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_starttls: bool = True
    smtp_ssl: bool = False
    smtp_timeout_seconds: int = 15
    # Optional Web Push: use one VAPID key pair per deployment and keep private key server-only.
    web_push_vapid_private_key: str = ""  # Base64url DER EC P-256 private key, generated with scripts/generate_vapid_keys.py
    web_push_vapid_public_key: str = ""   # Base64url uncompressed P-256 public key
    web_push_vapid_subject: str = ""      # e.g. mailto:alerts@example.com
    web_push_allowed_hosts: str = "fcm.googleapis.com,updates.push.services.mozilla.com,web.push.apple.com"
    calendar_reminder_grace_minutes: int = 20
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @property
    def host_allowlist(self) -> set[str]:
        return {part.strip().lower() for part in self.allowed_odoo_hosts.split(",") if part.strip()}


settings = Settings()
