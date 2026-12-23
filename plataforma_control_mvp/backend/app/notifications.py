"""Optional outbound email for owner-owned alerts and digest reports.

Queues and sends only data already stored in the platform. No Odoo access.
Notices are opt-in; SMTP secrets are server-only; no exception contents logged.
"""
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import make_msgid
from smtplib import SMTP, SMTP_SSL
from zoneinfo import ZoneInfo
from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session
from app import models
from app.config import settings
from app.alerts import ALERT_METRICS, OPERATORS

MADRID = ZoneInfo("Europe/Madrid")
SEVERITIES = {"info": 0, "warning": 1, "critical": 2}
MAIL_LIMIT = 3


def mail_ready() -> bool:
    return bool(settings.smtp_host.strip() and settings.smtp_from.strip() and
                1 <= settings.smtp_port <= 65535 and (settings.smtp_ssl or settings.smtp_starttls))


def email_address(raw: str | None) -> str | None:
    if not raw or not raw.strip():
        return None
    try:
        # Avoid Unicode/newline header injection, enforce a real address syntax.
        result = str(TypeAdapter(EmailStr).validate_python(raw.strip()))
    except ValidationError:
        raise ValueError("Indica un correo electrónico válido para los avisos") from None
    if len(result) > 254:
        raise ValueError("Correo electrónico demasiado largo")
    return result


def pref_json(p: models.NotificationPreference | None) -> dict:
    return {"recipient_email": (p.recipient_email or "") if p else "",
            "alerts_enabled": p.alerts_enabled if p else False,
            "minimum_severity": p.minimum_severity if p else "warning",
            "digest_frequency": p.digest_frequency if p else "none",
            "digest_hour": p.digest_hour if p else 8,
            "smtp_configured": mail_ready()}


def delivery_json(d: models.NotificationDelivery) -> dict:
    return {"id": d.id, "kind": d.kind, "state": d.state,
            "created_at": d.created_at.isoformat(),
            "sent_at": d.sent_at.isoformat() if d.sent_at else None,
            "attempts": d.attempts, "last_error_code": d.last_error_code}


def _clean(value: str, max_len: int = 90) -> str:
    return " ".join(str(value).split())[:max_len]


def enqueue_new_alert(db: Session, control: models.Control, rule: models.AlertRule,
                      event: models.AlertEvent) -> bool:
    pref = db.get(models.NotificationPreference, control.owner_id)
    if not pref or not pref.alerts_enabled or not pref.recipient_email:
        return False
    if SEVERITIES.get(rule.severity, -1) < SEVERITIES.get(pref.minimum_severity, 1):
        return False
    db.flush()  # assign alert event ID so dedupe survives crashes and retries
    label = ALERT_METRICS.get(control.kind, {}).get(rule.metric_code, rule.metric_code)
    subject = "[Plataforma de Control] Nuevo aviso: " + _clean(control.title, 60)
    body = ("Se ha abierto un aviso en uno de tus controles.\n\n"
            f"Control: {_clean(control.title)}\n"
            f"Indicador: {_clean(label)}\n"
            f"Condición: {OPERATORS.get(rule.operator, rule.operator)} {rule.threshold:g}\n"
            f"Valor observado: {event.observed_value:g}\n"
            f"Nivel: {rule.severity}\n\n"
            "Consulta la plataforma para confirmar la situación.\n"
            "Este mensaje no significa que se haya registrado una operación contable.\n")
    db.add(models.NotificationDelivery(owner_id=control.owner_id,
        dedupe_key="alert:" + event.id, kind="alert", recipient_email=pref.recipient_email,
        subject=subject, body=body, alert_event_id=event.id))
    return True


def _digest_body(db: Session, owner_id: str, today: datetime, freq: str) -> str | None:
    controls = db.query(models.Control).filter_by(owner_id=owner_id).order_by(models.Control.position).all()
    if not controls:
        return None
    active_alerts = db.query(models.AlertEvent).filter_by(owner_id=owner_id, resolved_at=None).count()
    lines = [f"Resumen {('diario' if freq == 'daily' else 'semanal')} de la Plataforma de Control",
             f"Fecha: {today.strftime('%d/%m/%Y')} (Europe/Madrid)",
             f"Avisos activos: {active_alerts}", ""]
    for control in controls[:20]:
        snapshot = (db.query(models.Snapshot).filter_by(owner_id=owner_id, control_id=control.id)
            .order_by(models.Snapshot.observed_at.desc()).first())
        lines.append(f"{_clean(control.title)}:")
        if not snapshot:
            lines.append("  - Sin sincronización disponible")
        elif snapshot.payload.get("complete") is not True:
            lines.append("  - Lectura incompleta; revisa el control antes de interpretar cifras")
        else:
            captured = snapshot.observed_at.strftime('%d/%m/%Y %H:%M UTC') if snapshot.observed_at else 'sin fecha'
            lines.append(f"  - Última sincronización: {captured}")
            cards = [c for c in snapshot.payload.get("cards", []) if isinstance(c, dict) and
                     not c.get("provisional") and isinstance(c.get("value"), (int, float)) and
                     not isinstance(c.get("value"), bool)]
            if not cards:
                lines.append("  - Sin métricas definitivas disponibles")
            for card in cards[:3]:
                lines.append(f"  - {_clean(card.get('label', 'Indicador'))}: "
                             f"{card['value']:g} {_clean(card.get('unit', ''), 25)}")
        lines.append("")
    if len(controls) > 20:
        lines.append(f"Y {len(controls) - 20} controles adicionales.\n")
    lines.extend(["Los estados son los actuales del último snapshot, no movimientos históricos.",
                  "Las compras no equivalen necesariamente a gastos y no se calculan márgenes.",
                  "Este correo se envía únicamente porque activaste el informe en tu cuenta."])
    return "\n".join(lines)


def enqueue_due_digests(db: Session, utc_now: datetime | None = None) -> int:
    """One message per Madrid calendar day / ISO week. Safe to call every poll."""
    local = (utc_now or models.now()).astimezone(MADRID)
    count = 0
    preferences = db.query(models.NotificationPreference).filter(
        models.NotificationPreference.digest_frequency.in_(["daily", "weekly"]),
        models.NotificationPreference.recipient_email.isnot(None)).all()
    for pref in preferences:
        if local.hour < pref.digest_hour:
            continue
        if pref.digest_frequency == "weekly" and local.weekday() != 0:
            continue
        date_key = local.strftime("%Y-%m-%d") if pref.digest_frequency == "daily" else local.strftime("%G-W%V")
        key = f"digest:{pref.owner_id}:{pref.digest_frequency}:{date_key}"
        if db.query(models.NotificationDelivery.id).filter_by(dedupe_key=key).first():
            continue
        body = _digest_body(db, pref.owner_id, local, pref.digest_frequency)
        if body is None:
            continue
        db.add(models.NotificationDelivery(owner_id=pref.owner_id, kind="digest", dedupe_key=key,
            recipient_email=pref.recipient_email,
            subject=f"[Plataforma de Control] Resumen {date_key}", body=body))
        count += 1
    # Caller must commit; dedicated worker only, using one active worker.
    return count


def queue_test(db: Session, pref: models.NotificationPreference) -> models.NotificationDelivery:
    delivery = models.NotificationDelivery(owner_id=pref.owner_id, kind="test",
        dedupe_key="test:" + models.new_id(), recipient_email=pref.recipient_email,
        subject="[Plataforma de Control] Prueba de notificaciones",
        body=("La configuración de correo de la Plataforma de Control está funcionando.\n"
              "Este mensaje no incluye información de los Odoo.\n"))
    db.add(delivery)
    return delivery


def _send_email(delivery: models.NotificationDelivery) -> None:
    if not mail_ready():
        raise RuntimeError("smtp_not_configured")
    msg = EmailMessage()
    msg["From"] = settings.smtp_from
    msg["To"] = delivery.recipient_email
    msg["Subject"] = delivery.subject
    # Stable Message-ID; supports deduplication where mail providers offer it.
    msg["Message-ID"] = f"<{delivery.id}@plataforma-control.internal>"
    msg.set_content(delivery.body, charset="utf-8")
    server_cls = SMTP_SSL if settings.smtp_ssl else SMTP
    with server_cls(settings.smtp_host, settings.smtp_port,
                    timeout=max(1, min(settings.smtp_timeout_seconds, 60))) as smtp:
        if not settings.smtp_ssl:
            smtp.starttls()
        if settings.smtp_username:
            smtp.login(settings.smtp_username, settings.smtp_password)
        smtp.send_message(msg)


def _still_authorized(db: Session, d: models.NotificationDelivery) -> bool:
    pref = db.get(models.NotificationPreference, d.owner_id)
    if not pref or not pref.recipient_email or d.recipient_email != pref.recipient_email:
        return False
    if d.kind == "alert":
        if not pref.alerts_enabled:
            return False
        event = db.get(models.AlertEvent, d.alert_event_id)
        if not event or event.owner_id != d.owner_id or event.resolved_at:
            return False
        rule = db.get(models.AlertRule, event.rule_id)
        return bool(rule and SEVERITIES.get(rule.severity, -1) >= SEVERITIES.get(pref.minimum_severity, 1))
    if d.kind == "digest":
        return pref.digest_frequency != "none"
    return d.kind == "test"


def claim_delivery(db: Session, utc_now: datetime | None = None) -> str | None:
    today = utc_now or models.now()
    # A sending process that died might have sent: at-least-once SMTP semantics.
    stale = today - timedelta(minutes=12)
    db.query(models.NotificationDelivery).filter(
        models.NotificationDelivery.state == "sending",
        models.NotificationDelivery.locked_at < stale).update({
            "state": "pending", "next_attempt_at": today}, synchronize_session=False)
    d = db.execute(select(models.NotificationDelivery).where(
        models.NotificationDelivery.state == "pending",
        models.NotificationDelivery.next_attempt_at <= today
    ).order_by(models.NotificationDelivery.created_at)
        .with_for_update(skip_locked=True).limit(1)).scalars().first()
    if not d:
        db.commit()
        return None
    d.state = "sending"
    d.locked_at = today
    d.attempts += 1
    delivery_id = d.id
    db.commit()
    return delivery_id


def process_delivery(db: Session, delivery_id: str) -> bool:
    d = db.get(models.NotificationDelivery, delivery_id)
    if not d or d.state != "sending":
        return False
    if not _still_authorized(db, d):
        d.state, d.last_error_code, d.locked_at = "skipped", "preference_changed", None
        db.commit()
        return False
    try:
        _send_email(d)
    except Exception as exc:
        d.last_error_code = type(exc).__name__[:100]
        if d.attempts >= MAIL_LIMIT:
            d.state = "failed"
        else:
            d.state = "pending"
            d.next_attempt_at = models.now() + timedelta(minutes=[1, 5][min(d.attempts-1, 1)])
        d.locked_at = None
        db.commit()
        return False
    d.state, d.sent_at, d.locked_at, d.last_error_code = "sent", models.now(), None, None
    db.commit()
    return True
