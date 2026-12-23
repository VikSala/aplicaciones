"""Opt-in calendar reminders for owned/shared workspaces. No Odoo dependency.

The worker is the only sender. Delivery is at-least-once: a crash after an
SMTP/WebPush acceptance may cause one duplicate, but never a silent false claim
that a message was delivered. Push contents contain no private event details.
"""
from datetime import datetime, timedelta, timezone
import base64
import hashlib
import ipaddress
import json
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models
from app.config import settings
from app.db import get_db
from app.notifications import email_address, mail_ready, _send_email
from app.security import current_user, encrypt, decrypt

router = APIRouter(prefix="/api/v1", tags=["Avisos de calendario"])


class CalendarPreferenceInput(BaseModel):
    email_enabled: bool = False
    push_enabled: bool = False
    recipient_email: str = Field(default="", max_length=254)


class SubscriptionKeys(BaseModel):
    p256dh: str = Field(min_length=50, max_length=200)
    auth: str = Field(min_length=15, max_length=100)


class PushSubscriptionInput(BaseModel):
    endpoint: str = Field(min_length=30, max_length=2048)
    keys: SubscriptionKeys


def utc(value: datetime) -> datetime:
    """SQLite stores naive UTC, PostgreSQL stores aware UTC."""
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def push_ready() -> bool:
    return bool(settings.web_push_vapid_private_key and settings.web_push_vapid_public_key and
                (settings.web_push_vapid_subject.startswith("mailto:") or
                 settings.web_push_vapid_subject.startswith("https://")))


def host_allowed(endpoint: str) -> bool:
    try:
        url = urlsplit(endpoint)
        host = (url.hostname or '').lower().rstrip('.')
        try:
            ipaddress.ip_address(host)  # Reject IP endpoints, public or private.
            return False
        except ValueError:
            pass
        allowed = {x.strip().lower() for x in settings.web_push_allowed_hosts.split(',') if x.strip()}
        return (url.scheme == 'https' and bool(host) and host in allowed and
                url.port in (None, 443) and not url.username and not url.password and
                not url.fragment and not any(x in endpoint for x in ('\r', '\n')))
    except ValueError:  # e.g. malformed ports/hosts
        return False


def key_allowed(value: str, min_bytes: int, max_bytes: int) -> bool:
    try:
        raw = base64.urlsafe_b64decode(value + '=' * (-len(value) % 4))
        return min_bytes <= len(raw) <= max_bytes and value.strip('ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_') == ''
    except Exception:
        return False


def preference(db: Session, uid: str) -> models.CalendarNotificationPreference | None:
    return db.get(models.CalendarNotificationPreference, uid)


def preference_json(db: Session, uid: str) -> dict:
    p = preference(db, uid)
    devices = db.query(models.CalendarPushSubscription).filter_by(user_id=uid).count()
    return {"email_enabled": bool(p and p.email_enabled), "push_enabled": bool(p and p.push_enabled),
            "recipient_email": p.recipient_email if p and p.recipient_email else '',
            "email_available": mail_ready(), "push_available": push_ready(),
            "vapid_public_key": settings.web_push_vapid_public_key if push_ready() else '',
            "registered_devices": devices}


@router.get('/calendar-notification-preferences')
def get_preferences(db: Session = Depends(get_db), user=Depends(current_user)):
    return preference_json(db, user.id)


@router.put('/calendar-notification-preferences')
def put_preferences(form: CalendarPreferenceInput, db: Session = Depends(get_db), user=Depends(current_user)):
    try:
        address = email_address(form.recipient_email)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    if form.email_enabled and (not mail_ready() or not address):
        raise HTTPException(422, 'Para activar el correo, configura SMTP e indica una dirección válida')
    if form.push_enabled and not push_ready():
        raise HTTPException(422, 'Las notificaciones push no están configuradas en el servidor')
    p = preference(db, user.id)
    if not p:
        p = models.CalendarNotificationPreference(user_id=user.id)
        db.add(p)
    p.email_enabled, p.push_enabled, p.recipient_email = form.email_enabled, form.push_enabled, address
    db.commit()
    return preference_json(db, user.id)


@router.post('/calendar-push-subscriptions', status_code=201)
def add_subscription(form: PushSubscriptionInput, db: Session = Depends(get_db), user=Depends(current_user)):
    if not push_ready():
        raise HTTPException(503, 'Push no configurado')
    if not host_allowed(form.endpoint):
        raise HTTPException(422, 'Servidor de suscripción push no permitido')
    if not key_allowed(form.keys.p256dh, 65, 65) or not key_allowed(form.keys.auth, 16, 16):
        raise HTTPException(422, 'Claves de suscripción inválidas')
    hash_key = hashlib.sha256(form.endpoint.encode()).hexdigest()
    existing = db.query(models.CalendarPushSubscription).filter_by(endpoint_digest=hash_key).first()
    if existing and existing.user_id != user.id:
        # Do not transfer a subscription from one account to another silently.
        raise HTTPException(409, 'Esta suscripción ya pertenece a otra cuenta')
    if not existing and db.query(models.CalendarPushSubscription).filter_by(user_id=user.id).count() >= 10:
        raise HTTPException(409, 'Máximo de 10 dispositivos; elimina uno antes de añadir otro')
    sub = existing or models.CalendarPushSubscription(user_id=user.id, endpoint_digest=hash_key)
    sub.endpoint_ciphertext = encrypt(form.endpoint)
    sub.p256dh_ciphertext = encrypt(form.keys.p256dh)
    sub.auth_ciphertext = encrypt(form.keys.auth)
    db.add(sub)
    p = preference(db, user.id)
    if not p:
        p = models.CalendarNotificationPreference(user_id=user.id)
        db.add(p)
    p.push_enabled = True
    db.commit()
    return preference_json(db, user.id)


class RemoveSubscription(BaseModel):
    endpoint: str = Field(min_length=30, max_length=2048)


@router.delete('/calendar-push-subscriptions')
def remove_subscription(form: RemoveSubscription, db: Session = Depends(get_db), user=Depends(current_user)):
    key = hashlib.sha256(form.endpoint.encode()).hexdigest()
    db.query(models.CalendarPushSubscription).filter_by(user_id=user.id, endpoint_digest=key).delete()
    db.commit()
    return preference_json(db, user.id)


def allowed_workspaces(db: Session, user_id: str) -> set[str]:
    owned = db.query(models.CalendarWorkspace.id).filter_by(owner_id=user_id).all()
    shared = db.query(models.CalendarMembership.workspace_id).filter_by(user_id=user_id).all()
    return {v for (v,) in owned} | {v for (v,) in shared}


def active_access(db: Session, user_id: str, event: models.CalendarEvent) -> bool:
    calendar = db.get(models.PlatformCalendar, event.calendar_id)
    return bool(calendar and calendar.workspace_id in allowed_workspaces(db, user_id))


def due_at(event: models.CalendarEvent) -> datetime:
    return utc(event.start_at) - timedelta(minutes=event.reminder_minutes or 0)


def enqueue_calendar_reminders(db: Session, current: datetime | None = None) -> int:
    """A bounded scan; only reminders due recently, no historic catch-up flood."""
    clock = utc(current or models.now())
    grace = timedelta(minutes=max(1, min(settings.calendar_reminder_grace_minutes, 120)))
    start_limit, end_limit = clock - grace, clock + timedelta(days=7)
    # The 7-day bound matches the maximum configured 10080 minute advance notice.
    rows = db.query(models.CalendarEvent).filter(
        models.CalendarEvent.status != 'cancelled',
        models.CalendarEvent.start_at >= start_limit,
        models.CalendarEvent.start_at <= end_limit,
        (models.CalendarEvent.reminder_minutes.isnot(None) | (models.CalendarEvent.kind == 'reminder')),
    ).order_by(models.CalendarEvent.start_at).limit(5000).all()
    queued = 0
    members_by_workspace: dict[str, set[str]] = {}
    for event in rows:
        due = due_at(event)
        if not (clock - grace <= due <= clock):
            continue
        calendar = db.get(models.PlatformCalendar, event.calendar_id)
        if not calendar:
            continue
        if calendar.workspace_id not in members_by_workspace:
            ws = db.get(models.CalendarWorkspace, calendar.workspace_id)
            if not ws:
                continue
            members = db.query(models.CalendarMembership.user_id).filter_by(workspace_id=ws.id).all()
            members_by_workspace[ws.id] = {ws.owner_id} | {id for (id,) in members}
        for uid in members_by_workspace[calendar.workspace_id]:
            pref = preference(db, uid)
            if not pref:
                continue
            channels = []
            if pref.email_enabled and pref.recipient_email and mail_ready():
                channels.append(('email', None))
            if pref.push_enabled and push_ready():
                channels.extend(('push', sub.id) for sub in db.query(models.CalendarPushSubscription.id).filter_by(user_id=uid))
            for channel, sid in channels:
                # No changes in existing event table: version key uses original updated_at.
                key = hashlib.sha256(f'{event.id}:{utc(event.updated_at).isoformat()}:{uid}:{channel}:{sid or ""}:{due.isoformat()}'.encode()).hexdigest()
                if db.query(models.CalendarReminderDelivery.id).filter_by(dedupe_key=key).first():
                    continue
                db.add(models.CalendarReminderDelivery(user_id=uid, event_id=event.id,
                    dedupe_key=key, channel=channel, subscription_id=sid,
                    recipient_email=pref.recipient_email if channel == 'email' else None,
                    event_updated_at=utc(event.updated_at), due_at=due))
                queued += 1
    return queued


def claim_reminder(db: Session, current: datetime | None = None) -> str | None:
    clock = utc(current or models.now())
    db.query(models.CalendarReminderDelivery).filter(
        models.CalendarReminderDelivery.state == 'sending',
        models.CalendarReminderDelivery.locked_at < clock - timedelta(minutes=12)).update(
            {'state':'pending', 'next_attempt_at':clock}, synchronize_session=False)
    item = db.execute(select(models.CalendarReminderDelivery).where(
        models.CalendarReminderDelivery.state == 'pending',
        models.CalendarReminderDelivery.next_attempt_at <= clock
    ).order_by(models.CalendarReminderDelivery.created_at)
        .with_for_update(skip_locked=True).limit(1)).scalars().first()
    if not item:
        db.commit()
        return None
    item.state, item.locked_at, item.attempts = 'sending', clock, item.attempts + 1
    rid = item.id
    db.commit()
    return rid


def still_authorized(db: Session, delivery: models.CalendarReminderDelivery, current: datetime | None = None) -> bool:
    event = db.get(models.CalendarEvent, delivery.event_id)
    p = preference(db, delivery.user_id)
    clock = utc(current or models.now())
    if not event or not p or event.status == 'cancelled' or not active_access(db, delivery.user_id, event):
        return False
    if utc(event.updated_at) != utc(delivery.event_updated_at) or due_at(event) != utc(delivery.due_at):
        return False
    # Do not deliver very late or after the event has already ended.
    if clock < utc(delivery.due_at) or clock > utc(event.end_at) or clock > utc(delivery.due_at) + timedelta(minutes=30):
        return False
    if delivery.channel == 'email':
        return bool(p.email_enabled and mail_ready() and p.recipient_email == delivery.recipient_email)
    if delivery.channel == 'push':
        sub = db.get(models.CalendarPushSubscription, delivery.subscription_id)
        return bool(p.push_enabled and push_ready() and sub and sub.user_id == delivery.user_id)
    return False


def send_push(db: Session, delivery: models.CalendarReminderDelivery, event: models.CalendarEvent) -> None:
    # Import at dispatch time, not during API startup; operator can disable push.
    from pywebpush import webpush
    sub = db.get(models.CalendarPushSubscription, delivery.subscription_id)
    endpoint = decrypt(sub.endpoint_ciphertext)
    if not host_allowed(endpoint):
        raise ValueError('invalid_push_host')
    payload = {'title': 'Plataforma de Control',
               'body': 'Tienes un recordatorio de calendario. Accede para ver los detalles.',
               'url': f'/calendarios/{event.calendar_id}', 'tag': f'calendar-reminder-{event.id}'}
    webpush(subscription_info={'endpoint': endpoint, 'keys': {
            'p256dh': decrypt(sub.p256dh_ciphertext), 'auth': decrypt(sub.auth_ciphertext)}},
            data=json.dumps(payload), vapid_private_key=settings.web_push_vapid_private_key,
            vapid_claims={'sub': settings.web_push_vapid_subject}, ttl=1800, timeout=10)


def process_reminder(db: Session, delivery_id: str) -> bool:
    item = db.get(models.CalendarReminderDelivery, delivery_id)
    if not item or item.state != 'sending':
        return False
    if not still_authorized(db, item):
        item.state, item.last_error_code, item.locked_at = 'skipped', 'outdated_or_revoked', None
        db.commit()
        return False
    event = db.get(models.CalendarEvent, item.event_id)
    calendar = db.get(models.PlatformCalendar, event.calendar_id)
    try:
        if item.channel == 'email':
            # Existing SMTP sender uses the durable outbox object's public fields.
            local = utc(event.start_at).astimezone(ZoneInfo(calendar.timezone))
            class Mail:
                id = item.id
                recipient_email = item.recipient_email
                subject = '[Plataforma de Control] Recordatorio de calendario'
                body = (f'Calendario: {calendar.name}\nCita: {event.title}\n'
                        f'Inicio: {local.strftime("%d/%m/%Y %H:%M %Z")}\n'
                        'Entra en la plataforma para consultar o gestionar el evento.\n')
            _send_email(Mail())
        elif item.channel == 'push':
            send_push(db, item, event)
        else:
            raise ValueError('channel_not_supported')
    except Exception as exc:
        # Never log URL, keys or potentially private email/body.
        item.last_error_code = type(exc).__name__[:80]
        status = getattr(getattr(exc, 'response', None), 'status_code', None)
        if item.channel == 'push' and status in (404, 410):
            sub = db.get(models.CalendarPushSubscription, item.subscription_id)
            if sub:
                db.delete(sub)
            item.state = 'skipped'
        elif item.attempts >= 3:
            item.state = 'failed'
        else:
            item.state = 'pending'
            item.next_attempt_at = models.now() + timedelta(minutes=[1, 5][min(item.attempts - 1, 1)])
        item.locked_at = None
        db.commit()
        return False
    item.state, item.sent_at, item.locked_at, item.last_error_code = 'sent', models.now(), None, None
    db.commit()
    return True
