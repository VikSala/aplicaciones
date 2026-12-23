"""v1.0: independently scoped agent API and read-only iCalendar interoperability.

Never grant an agent Odoo or other-platform permissions. Bearer agent tokens are
only accepted at /agent routes; ICS feed links are strictly read-only.
"""
import hashlib
import json
import secrets
from datetime import datetime, timedelta, timezone
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.orm import Session

from app import models
from app.calendar_api import (calendar_for, workspace_for, normalize, date_range,
    resource_for, resource_hours, resource_map, event_json, iso_utc,
    create_event_core, update_event_core, RecurringInput, EventEdit, lock_calendar,
    lock_resource, conflict, resource_conflict)
from app.db import get_db
from app.security import current_user, digest

router = APIRouter(prefix="/api/v1", tags=["Calendarios: integración"])
AGENT_RPM = 60
UTC = timezone.utc


def utc(value):
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def owner_calendar(db, cid, user):
    cal = calendar_for(db, cid, user)
    workspace_for(db, cal.workspace_id, user, owner=True)
    return cal


class CredentialCreate(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    calendar_id: str
    can_write: bool = False
    expires_days: int = Field(default=90, ge=1, le=90)


class FeedCreate(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    include_details: bool = False
    expires_days: int = Field(default=180, ge=1, le=365)


def agent_meta(c):
    return {"id": c.id, "name": c.name, "calendar_id": c.calendar_id,
            "can_write": c.can_write, "hint": c.token_hint,
            "created_at": iso_utc(c.created_at), "expires_at": iso_utc(c.expires_at),
            "revoked_at": iso_utc(c.revoked_at) if c.revoked_at else None,
            "last_used_at": iso_utc(c.last_used_at) if c.last_used_at else None}


def feed_meta(c):
    return {"id": c.id, "name": c.name, "include_details": c.include_details,
            "expires_at": iso_utc(c.expires_at), "revoked_at": iso_utc(c.revoked_at) if c.revoked_at else None}


@router.get("/workspaces/{wid}/agent-credentials")
def list_agents(wid: str, db: Session = Depends(get_db), user=Depends(current_user)):
    workspace_for(db, wid, user, owner=True)
    return [agent_meta(c) for c in db.query(models.CalendarAgentCredential).filter_by(
        workspace_id=wid).order_by(models.CalendarAgentCredential.created_at.desc()).limit(200).all()]


@router.post("/workspaces/{wid}/agent-credentials", status_code=201)
def create_agent(wid: str, form: CredentialCreate, db: Session = Depends(get_db), user=Depends(current_user)):
    workspace_for(db, wid, user, owner=True)
    calendar = db.query(models.PlatformCalendar).filter_by(id=form.calendar_id, workspace_id=wid).first()
    if calendar is None:
        raise HTTPException(422, "Selecciona un calendario de esta empresa")
    now = models.now()
    count = db.query(models.CalendarAgentCredential).filter(
        models.CalendarAgentCredential.workspace_id == wid,
        models.CalendarAgentCredential.revoked_at.is_(None),
        models.CalendarAgentCredential.expires_at > now).count()
    if count >= 10:
        raise HTTPException(409, "Máximo 10 credenciales activas por empresa")
    secret = "pca_" + secrets.token_urlsafe(36)
    c = models.CalendarAgentCredential(
        workspace_id=wid, calendar_id=calendar.id, owner_id=user.id,
        name=form.name.strip(), can_write=form.can_write,
        token_digest=digest(secret), token_hint=secret[-8:],
        expires_at=now+timedelta(days=form.expires_days))
    db.add(c)
    db.commit()
    return {**agent_meta(c), "token": secret, "warning": "Copia esta credencial: no se volverá a mostrar"}


@router.delete("/workspaces/{wid}/agent-credentials/{credential_id}")
def revoke_agent(wid: str, credential_id: str, db: Session = Depends(get_db), user=Depends(current_user)):
    workspace_for(db, wid, user, owner=True)
    c = db.query(models.CalendarAgentCredential).filter_by(id=credential_id, workspace_id=wid).first()
    if not c:
        raise HTTPException(404, "Credencial no encontrada")
    c.revoked_at = models.now()
    db.commit()
    return {"ok": True}


def agent_auth(authorization: str | None = Header(default=None), db: Session = Depends(get_db)):
    """No browser session/CSRF needed: explicit header bearer and per-token quota."""
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "Se requiere credencial de agente")
    secret = authorization[7:]
    if not secret.startswith("pca_") or not 45 <= len(secret) <= 100:
        raise HTTPException(401, "Credencial inválida")
    q = db.query(models.CalendarAgentCredential).filter_by(token_digest=digest(secret))
    if db.get_bind().dialect.name == "postgresql":
        q = q.with_for_update()
    c = q.first()
    now = models.now()
    if c is None or c.revoked_at is not None or utc(c.expires_at) <= now:
        raise HTTPException(401, "Credencial caducada o revocada")
    calendar = db.get(models.PlatformCalendar, c.calendar_id)
    ws = db.get(models.CalendarWorkspace, c.workspace_id)
    if not calendar or not ws or calendar.workspace_id != ws.id or ws.owner_id != c.owner_id:
        raise HTTPException(401, "Credencial sin autorización")
    if c.quota_start_at is None or now - utc(c.quota_start_at) >= timedelta(minutes=1):
        c.quota_start_at = now
        c.quota_count = 0
    if c.quota_count >= AGENT_RPM:
        raise HTTPException(429, "Límite de 60 solicitudes por minuto", headers={"Retry-After": "60"})
    c.quota_count += 1
    c.last_used_at = now
    db.commit()
    return c


def require_write(c):
    if not c.can_write:
        raise HTTPException(403, "Esta credencial solo permite lectura")


def agent_range(start: datetime, end: datetime, days=14):
    if not start.tzinfo or not end.tzinfo or end <= start or end-start > timedelta(days=days):
        raise HTTPException(422, f"Rango inválido (máximo {days} días y zona horaria)")
    if utc(start) < models.now() - timedelta(minutes=2):
        raise HTTPException(422, "El rango debe ser futuro")


def busy_rows(db, c, start, end, rid=None):
    base = db.query(models.CalendarEvent).filter(
        models.CalendarEvent.start_at < utc(end), models.CalendarEvent.end_at > utc(start),
        models.CalendarEvent.blocks_availability.is_(True),
        models.CalendarEvent.status != "cancelled")
    if rid:
        resource_for(db, c.workspace_id, rid)
        base = base.join(models.CalendarResourceBooking,
            models.CalendarResourceBooking.event_id == models.CalendarEvent.id).filter(
            models.CalendarResourceBooking.resource_id == rid)
    else:
        base = base.filter(models.CalendarEvent.calendar_id == c.calendar_id)
    rows = base.order_by(models.CalendarEvent.start_at).limit(1001).all()
    if len(rows) > 1000:
        raise HTTPException(413, "Reduce el intervalo")
    return rows


def intervals(rows):
    return [{"start_at": iso_utc(e.start_at), "end_at": iso_utc(e.end_at)} for e in rows]


@router.get("/agent/context")
def agent_context(c=Depends(agent_auth), db: Session = Depends(get_db)):
    ws = db.get(models.CalendarWorkspace, c.workspace_id)
    cal = db.get(models.PlatformCalendar, c.calendar_id)
    resources = db.query(models.CalendarResource).filter_by(workspace_id=c.workspace_id).order_by(models.CalendarResource.name).limit(101).all()
    return {"workspace": {"id": ws.id, "name": ws.name},
            "calendar": {"id": cal.id, "name": cal.name, "timezone": cal.timezone},
            "can_write": c.can_write, "rate_limit_per_minute": AGENT_RPM,
            "resources": [{"id": r.id, "name": r.name, "timezone": r.timezone,
                           "weekly_hours": r.weekly_hours} for r in resources[:100]],
            "resources_truncated": len(resources) > 100}


@router.get("/agent/availability")
def agent_availability(start: datetime, end: datetime, resource_id: str | None = None,
                       c=Depends(agent_auth), db: Session = Depends(get_db)):
    agent_range(start, end)
    r = resource_for(db, c.workspace_id, resource_id) if resource_id else None
    calendar_busy = busy_rows(db, c, start, end)
    resource_busy = busy_rows(db, c, start, end, resource_id) if resource_id else []
    inside = resource_hours(r, start, end) if r else True
    return {"available": inside and not (calendar_busy or resource_busy),
            "inside_working_hours": inside,
            "calendar_busy": intervals(calendar_busy),
            "resource_busy": intervals(resource_busy)}


@router.get("/agent/slots")
def agent_slots(start: datetime, end: datetime,
                duration_minutes: int = Query(default=60, ge=15, le=480),
                step_minutes: int = Query(default=30, ge=15, le=120),
                limit: int = Query(default=12, ge=1, le=50),
                resource_id: str | None = None,
                c=Depends(agent_auth), db: Session = Depends(get_db)):
    agent_range(start, end)
    resource = resource_for(db, c.workspace_id, resource_id) if resource_id else None
    busy = busy_rows(db, c, start, end)
    if resource:
        busy += busy_rows(db, c, start, end, resource.id)
    bounds = [(utc(e.start_at), utc(e.end_at)) for e in busy]
    result = []
    current = utc(start)
    stop = utc(end)
    duration = timedelta(minutes=duration_minutes)
    step = timedelta(minutes=step_minutes)
    while current + duration <= stop and len(result) < limit:
        finish = current + duration
        if (resource is None or resource_hours(resource, current, finish)) and not any(
            current < last and finish > first for first, last in bounds):
            result.append({"start_at": current.isoformat(), "end_at": finish.isoformat()})
        current += step
    return {"slots": result, "timezone": db.get(models.PlatformCalendar, c.calendar_id).timezone,
            "duration_minutes": duration_minutes, "truncated": len(result) >= limit}


class AgentAppointment(BaseModel):
    title: str = Field(min_length=1, max_length=180)
    description: str = Field(default="", max_length=4000)
    location: str = Field(default="", max_length=250)
    start_at: datetime
    end_at: datetime
    resource_id: str | None = None
    status: Literal["confirmed", "tentative"] = "confirmed"
    kind: Literal["appointment", "meeting"] = "appointment"
    request_key: str = Field(min_length=8, max_length=60)

    @model_validator(mode="after")
    def check(self):
        if not self.title.strip():
            raise ValueError("El título no puede estar vacío")
        if not self.start_at.tzinfo or not self.end_at.tzinfo:
            raise ValueError("Incluye zona horaria")
        if self.start_at >= self.end_at or self.end_at-self.start_at > timedelta(hours=8):
            raise ValueError("Duración inválida (máximo 8 horas)")
        return self


class AgentEdit(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=180)
    description: str | None = Field(default=None, max_length=4000)
    location: str | None = Field(default=None, max_length=250)
    start_at: datetime | None = None
    end_at: datetime | None = None
    resource_id: str | None = None
    status: Literal["confirmed", "tentative", "cancelled"] | None = None


def agent_event(db, c, eid):
    e = db.query(models.CalendarEvent).join(models.CalendarAgentEvent,
        models.CalendarAgentEvent.event_id == models.CalendarEvent.id).filter(
        models.CalendarEvent.id == eid,
        models.CalendarEvent.calendar_id == c.calendar_id).first()
    if not e:
        raise HTTPException(404, "Cita gestionada por agente no encontrada")
    return e


@router.post("/agent/appointments", status_code=201)
def book_agent(form: AgentAppointment, c=Depends(agent_auth), db: Session = Depends(get_db)):
    require_write(c)
    agent_range(form.start_at, form.end_at, days=1)
    if utc(form.start_at) > models.now()+timedelta(days=180):
        raise HTTPException(422, "Solo se permiten reservas en los próximos 180 días")
    request_key = "agent:" + c.id + ":" + form.request_key
    fingerprint = hashlib.sha256(json.dumps(form.model_dump(mode="json"), sort_keys=True).encode()).hexdigest()
    # Serialise idempotency check and creation against simultaneous phone calls.
    lock_calendar(db, c.calendar_id)
    existing = db.query(models.CalendarEvent).filter_by(calendar_id=c.calendar_id, request_key=request_key).first()
    if existing:
        link = db.get(models.CalendarAgentEvent, existing.id)
        if not link or link.request_fingerprint != fingerprint:
            raise HTTPException(409, "La clave de solicitud ya se utilizó con datos diferentes")
        return event_json(existing, resource_map(db,[existing]).get(existing.id))
    user = db.get(models.User, c.owner_id)
    raw = form.model_dump(exclude={"request_key"})
    raw.update(request_key=request_key, blocks_availability=True)
    return create_event_core(c.calendar_id, RecurringInput(**raw), db=db, user=user,
                             agent_credential_id=c.id, agent_fingerprint=fingerprint)


@router.get("/agent/appointments")
def list_agent_appointments(start: datetime, end: datetime,
                            c=Depends(agent_auth), db: Session = Depends(get_db)):
    agent_range(start, end)
    rows = db.query(models.CalendarEvent).join(models.CalendarAgentEvent,
        models.CalendarAgentEvent.event_id == models.CalendarEvent.id).filter(
        models.CalendarEvent.calendar_id == c.calendar_id,
        models.CalendarEvent.start_at < utc(end),
        models.CalendarEvent.end_at > utc(start),
    ).order_by(models.CalendarEvent.start_at).limit(201).all()
    if len(rows) > 200:
        raise HTTPException(413, "Reduce el rango de citas")
    links = resource_map(db, rows)
    return [event_json(e, links.get(e.id)) for e in rows]


@router.get("/agent/appointments/{eid}")
def detail_agent_appointment(eid: str, c=Depends(agent_auth), db: Session = Depends(get_db)):
    e = agent_event(db, c, eid)
    return event_json(e, resource_map(db,[e]).get(e.id))


@router.patch("/agent/appointments/{eid}")
def change_agent(eid: str, form: AgentEdit, c=Depends(agent_auth), db: Session = Depends(get_db)):
    require_write(c)
    e = agent_event(db, c, eid)
    values = form.model_dump(exclude_unset=True)
    if not values or any(value is None for key,value in values.items() if key != "resource_id"):
        raise HTTPException(422, "No se permite una modificación vacía o nula")
    start = values.get("start_at", utc(e.start_at))
    end = values.get("end_at", utc(e.end_at))
    agent_range(start, end, days=1)
    if utc(start) > models.now()+timedelta(days=180):
        raise HTTPException(422, "Solo se permiten citas en los próximos 180 días")
    user = db.get(models.User, c.owner_id)
    return update_event_core(c.calendar_id, eid, EventEdit(**values), "single", db, user,
                             agent_credential_id=c.id)


@router.post("/agent/appointments/{eid}/cancel")
def cancel_agent(eid: str, c=Depends(agent_auth), db: Session = Depends(get_db)):
    require_write(c)
    e = agent_event(db, c, eid)
    user = db.get(models.User, c.owner_id)
    if e.status == "cancelled":
        return {"ok": True, "id": eid, "status": "cancelled"}
    update_event_core(c.calendar_id, eid, EventEdit(status="cancelled"), "single", db, user,
                      agent_credential_id=c.id, agent_action="agent_cancel")
    return {"ok": True, "id": eid, "status": "cancelled"}


# --- iCalendar (RFC 5545-compatible VEVENT, UTC timestamps) ---

def ics_escape(text: str) -> str:
    return str(text).replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\\n")


def ics_fold(line: str) -> str:
    # Fold physical lines to <=75 octets in linear time without breaking UTF-8.
    parts, buf, width = [], [], 0
    for ch in line:
        size = len(ch.encode("utf-8"))
        if width + size > 75:
            parts.append("".join(buf))
            buf = [" ", ch]
            width = 1 + size
        else:
            buf.append(ch)
            width += size
    parts.append("".join(buf))
    return "\r\n".join(parts)


def ics_utc(dt: datetime) -> str:
    return utc(dt).strftime("%Y%m%dT%H%M%SZ")


def ics_document(events, calendar_name, include_details=False):
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Plataforma de Control//Calendarios//ES",
             "CALSCALE:GREGORIAN", "METHOD:PUBLISH", "X-WR-CALNAME:"+ics_escape(calendar_name)]
    for e in events:
        show = bool(include_details)
        title = e.title if show else ("Ocupado" if e.blocks_availability else "Evento")
        lines.extend(["BEGIN:VEVENT", "UID:"+e.id+"@plataforma-control",
            "DTSTAMP:"+ics_utc(e.updated_at or e.created_at or models.now()),
            "DTSTART:"+ics_utc(e.start_at), "DTEND:"+ics_utc(e.end_at),
            "SUMMARY:"+ics_escape(title),
            "STATUS:"+({"cancelled":"CANCELLED","tentative":"TENTATIVE"}.get(e.status,"CONFIRMED")),
            "TRANSP:"+("OPAQUE" if e.blocks_availability else "TRANSPARENT"),
            "CLASS:PRIVATE"])
        if show:
            if e.description: lines.append("DESCRIPTION:"+ics_escape(e.description))
            if e.location: lines.append("LOCATION:"+ics_escape(e.location))
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return ("\r\n".join(ics_fold(line) for line in lines)+"\r\n").encode("utf-8")


def ics_events(db, cid, start, end, limit=2000):
    rows = db.query(models.CalendarEvent).filter(
        models.CalendarEvent.calendar_id == cid,
        models.CalendarEvent.start_at < utc(end),
        models.CalendarEvent.end_at > utc(start)).order_by(models.CalendarEvent.start_at).limit(limit+1).all()
    if len(rows) > limit:
        raise HTTPException(413, "Demasiados eventos para exportar")
    return rows


def ics_response(data, filename=None):
    headers = {"Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer",
               "X-Content-Type-Options": "nosniff", "X-Robots-Tag": "noindex"}
    if filename:
        headers["Content-Disposition"] = 'attachment; filename="calendar.ics"'
    return Response(content=data, media_type="text/calendar; charset=utf-8", headers=headers)


@router.get("/calendars/{cid}/export.ics")
def export_ics(cid: str, start: datetime, end: datetime,
               db: Session = Depends(get_db), user=Depends(current_user)):
    cal = calendar_for(db, cid, user)
    if not start.tzinfo or not end.tzinfo or end <= start or end-start > timedelta(days=366):
        raise HTTPException(422, "Intervalo inválido, máximo 366 días")
    return ics_response(ics_document(ics_events(db, cid, start, end), cal.name,
                                     include_details=True), filename="calendar.ics")


@router.get("/calendars/{cid}/feeds")
def list_feeds(cid: str, db: Session = Depends(get_db), user=Depends(current_user)):
    owner_calendar(db, cid, user)
    return [feed_meta(c) for c in db.query(models.CalendarFeedCredential).filter_by(
        calendar_id=cid).order_by(models.CalendarFeedCredential.created_at.desc()).limit(100).all()]


@router.post("/calendars/{cid}/feeds", status_code=201)
def create_feed(cid: str, form: FeedCreate, db: Session = Depends(get_db), user=Depends(current_user)):
    owner_calendar(db, cid, user)
    now = models.now()
    count = db.query(models.CalendarFeedCredential).filter(
        models.CalendarFeedCredential.calendar_id == cid,
        models.CalendarFeedCredential.revoked_at.is_(None),
        models.CalendarFeedCredential.expires_at > now).count()
    if count >= 10:
        raise HTTPException(409, "Máximo 10 suscripciones activas por calendario")
    secret = "pcf_" + secrets.token_urlsafe(36)
    c = models.CalendarFeedCredential(calendar_id=cid, owner_id=user.id,
        name=form.name.strip(), token_digest=digest(secret),
        include_details=form.include_details, expires_at=now+timedelta(days=form.expires_days))
    db.add(c)
    db.commit()
    return {**feed_meta(c), "url": f"/api/v1/calendar-feeds/{secret}.ics",
            "warning": "Guarda el enlace: se muestra una sola vez y concede acceso de solo lectura"}


@router.delete("/calendars/{cid}/feeds/{feed_id}")
def revoke_feed(cid: str, feed_id: str, db: Session = Depends(get_db), user=Depends(current_user)):
    owner_calendar(db, cid, user)
    c = db.query(models.CalendarFeedCredential).filter_by(id=feed_id, calendar_id=cid).first()
    if not c:
        raise HTTPException(404, "Suscripción no encontrada")
    c.revoked_at = models.now()
    db.commit()
    return {"ok": True}


@router.get("/calendar-feeds/{secret}.ics")
def subscribed_ics(secret: str, db: Session = Depends(get_db)):
    if not secret.startswith("pcf_") or not 45 <= len(secret) <= 100:
        raise HTTPException(404, "Calendario no encontrado")
    c = db.query(models.CalendarFeedCredential).filter_by(token_digest=digest(secret)).first()
    if not c or c.revoked_at or utc(c.expires_at) <= models.now():
        raise HTTPException(404, "Calendario no encontrado")
    cal = db.get(models.PlatformCalendar, c.calendar_id)
    if not cal or db.get(models.CalendarWorkspace, cal.workspace_id).owner_id != c.owner_id:
        raise HTTPException(404, "Calendario no encontrado")
    now = models.now()
    return ics_response(ics_document(ics_events(db, cal.id, now-timedelta(days=30),
        now+timedelta(days=365)), cal.name, include_details=c.include_details))
