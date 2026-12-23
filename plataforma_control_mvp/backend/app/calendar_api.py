"""First-party multi-company calendar API; independent from Odoo.

External/AI clients must authenticate with platform credentials and CSRF or a
future dedicated token mechanism. A calendar URL is *not* a bearer secret.
"""
from datetime import datetime, timedelta, timezone, time
from typing import Literal
import hashlib
import re
import uuid
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import or_, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app import models
from app.security import current_user

router = APIRouter(prefix="/api/v1", tags=["Calendarios"])
HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


class WorkspaceInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)

    @field_validator("name")
    @classmethod
    def clean(cls, s):
        if not s.strip():
            raise ValueError("Introduce un nombre")
        return s.strip()


class CalendarInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    color: str = "#2563eb"
    timezone: str = "Europe/Madrid"

    @field_validator("name")
    @classmethod
    def clean_name(cls, s):
        if not s.strip():
            raise ValueError("Introduce un nombre")
        return s.strip()

    @field_validator("color")
    @classmethod
    def clean_color(cls, s):
        if not HEX_COLOR.fullmatch(s):
            raise ValueError("Color inválido")
        return s

    @field_validator("timezone")
    @classmethod
    def check_timezone(cls, s):
        try:
            ZoneInfo(s)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("Zona horaria inválida") from None
        return s


class ResourceInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    timezone: str = "Europe/Madrid"
    weekly_hours: dict[str, list[str]] = Field(default_factory=lambda: {str(i): ["09:00", "18:00"] for i in range(5)})

    @model_validator(mode="after")
    def validate_hours(self):
        if not self.name.strip():
            raise ValueError("Introduce el nombre del recurso")
        try:
            ZoneInfo(self.timezone)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("Zona horaria inválida") from None
        for day, interval in self.weekly_hours.items():
            if day not in {str(i) for i in range(7)} or len(interval) != 2:
                raise ValueError("Días u horarios inválidos")
            try:
                times = [time.fromisoformat(v) for v in interval]
            except ValueError:
                raise ValueError("Hora inválida") from None
            if times[0] >= times[1]:
                raise ValueError("La hora final debe ser posterior")
        return self


class MemberInput(BaseModel):
    username: str = Field(min_length=1, max_length=255)
    role: Literal["viewer", "editor"] = "viewer"


class EventInput(BaseModel):
    title: str = Field(min_length=1, max_length=180)
    description: str = Field(default="", max_length=4000)
    location: str = Field(default="", max_length=250)
    kind: Literal["appointment", "meeting", "reminder", "task"] = "appointment"
    status: Literal["confirmed", "tentative", "cancelled"] = "confirmed"
    start_at: datetime
    end_at: datetime
    blocks_availability: bool = True
    reminder_minutes: int | None = Field(default=None, ge=0, le=10080)
    request_key: str | None = Field(default=None, min_length=8, max_length=128)
    resource_id: str | None = None

    @model_validator(mode="after")
    def check(self):
        if not self.title.strip():
            raise ValueError("Introduce un título")
        if not self.start_at.tzinfo or not self.end_at.tzinfo:
            raise ValueError("Las fechas deben incluir zona horaria")
        if self.start_at >= self.end_at or self.end_at - self.start_at > timedelta(days=30):
            raise ValueError("Intervalo de fechas inválido")
        return self


class EventEdit(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=180)
    description: str | None = Field(default=None, max_length=4000)
    location: str | None = Field(default=None, max_length=250)
    kind: Literal["appointment", "meeting", "reminder", "task"] | None = None
    status: Literal["confirmed", "tentative", "cancelled"] | None = None
    start_at: datetime | None = None
    end_at: datetime | None = None
    blocks_availability: bool | None = None
    reminder_minutes: int | None = Field(default=None, ge=0, le=10080)
    resource_id: str | None = None


class RecurringInput(EventInput):
    repeat: Literal["none", "daily", "weekly"] = "none"
    until: datetime | None = None

    @model_validator(mode="after")
    def verify_until(self):
        if self.repeat != "none":
            if not self.until or not self.until.tzinfo or self.until < self.start_at:
                raise ValueError("Indica fecha final válida para la repetición")
            if self.until - self.start_at > timedelta(days=365):
                raise ValueError("Máximo un año de repetición")
        return self


def member_role(db, workspace, user):
    if workspace.owner_id == user.id:
        return "owner"
    m = db.query(models.CalendarMembership).filter_by(workspace_id=workspace.id, user_id=user.id).first()
    return m.role if m else None


def workspace_for(db, workspace_id, user, edit=False, owner=False):
    ws = db.get(models.CalendarWorkspace, workspace_id)
    if not ws:
        raise HTTPException(404, "Empresa no encontrada")
    role = member_role(db, ws, user)
    if role is None:
        raise HTTPException(404, "Empresa no encontrada")
    if owner and role != "owner" or edit and role not in ("owner", "editor"):
        raise HTTPException(403, "No tienes permiso para modificar esta empresa")
    return ws


def calendar_for(db, cid, user, edit=False):
    calendar = db.get(models.PlatformCalendar, cid)
    if not calendar:
        raise HTTPException(404, "Calendario no encontrado")
    workspace_for(db, calendar.workspace_id, user, edit)
    return calendar


def event_for(db, cid, eid, user, edit=False):
    calendar_for(db, cid, user, edit)
    event = db.query(models.CalendarEvent).filter_by(id=eid, calendar_id=cid).first()
    if not event:
        raise HTTPException(404, "Evento no encontrado")
    return event


def workspace_json(ws, role):
    return {"id": ws.id, "name": ws.name, "role": role}


def calendar_json(c):
    return {"id": c.id, "workspace_id": c.workspace_id, "name": c.name,
            "color": c.color, "timezone": c.timezone, "url": f"/calendarios/{c.id}"}


def iso_utc(value):
    # SQLite strips TZ data; all persisted event instants are UTC.
    return value.replace(tzinfo=timezone.utc).isoformat() if value.tzinfo is None else value.isoformat()


def event_json(e, resource_id=None):
    return {"id": e.id, "calendar_id": e.calendar_id, "title": e.title,
            "description": e.description, "location": e.location, "kind": e.kind,
            "status": e.status, "start_at": iso_utc(e.start_at), "end_at": iso_utc(e.end_at),
            "blocks_availability": e.blocks_availability, "reminder_minutes": e.reminder_minutes,
            "series_id": e.series_id, "created_by": e.created_by, "resource_id": resource_id}


def normalize(value):
    return value.astimezone(timezone.utc)


def purge_past_events(db: Session, calendar: models.PlatformCalendar):
    """Keep the UI clean by removing events already finished before today in the
    calendar timezone. Current-day events are preserved until the day changes.
    """
    tz = ZoneInfo(calendar.timezone or "Europe/Madrid")
    cutoff_local = datetime.now(tz).replace(hour=0, minute=0, second=0, microsecond=0)
    cutoff = cutoff_local.astimezone(timezone.utc)
    db.query(models.CalendarEvent).filter(
        models.CalendarEvent.calendar_id == calendar.id,
        models.CalendarEvent.end_at < cutoff,
    ).delete(synchronize_session=False)
    db.commit()


def lock_calendar(db, cid):
    """Serialize conflicting reservations across workers on PostgreSQL.
    Lock must be acquired before checking existing rows and remain to commit.
    """
    if db.get_bind().dialect.name == "postgresql":
        number = int.from_bytes(hashlib.sha256(cid.encode()).digest()[:8], "big", signed=True)
        db.execute(text("SELECT pg_advisory_xact_lock(:lock)"), {"lock": number})


def conflict(db, calendar_id, start, end, except_id=None):
    q = db.query(models.CalendarEvent).filter(
        models.CalendarEvent.calendar_id == calendar_id,
        models.CalendarEvent.start_at < normalize(end),
        models.CalendarEvent.end_at > normalize(start),
        models.CalendarEvent.blocks_availability.is_(True),
        models.CalendarEvent.status != "cancelled",
    )
    if except_id:
        q = q.filter(models.CalendarEvent.id != except_id)
    return q.first()



def resource_for(db, workspace_id, rid):
    if not rid:
        return None
    resource = db.query(models.CalendarResource).filter_by(id=rid, workspace_id=workspace_id).first()
    if not resource:
        raise HTTPException(422, "Recurso no disponible para esta empresa")
    return resource


def resource_hours(resource, start, end):
    """A booking must fit entirely within a single local working-day interval."""
    tz = ZoneInfo(resource.timezone)
    local_start = normalize(start).astimezone(tz)
    local_end = normalize(end).astimezone(tz)
    if local_start.date() != local_end.date():
        return False
    bounds = resource.weekly_hours.get(str(local_start.weekday()))
    if not bounds:
        return False
    a, b = [time.fromisoformat(v) for v in bounds]
    return local_start.time().replace(tzinfo=None) >= a and local_end.time().replace(tzinfo=None) <= b


def lock_resource(db, rid):
    if db.get_bind().dialect.name == "postgresql":
        value = int.from_bytes(hashlib.sha256(("resource:" + rid).encode()).digest()[:8], "big", signed=True)
        db.execute(text("SELECT pg_advisory_xact_lock(:lock)"), {"lock": value})


def resource_conflict(db, rid, start, end, except_event=None):
    q = db.query(models.CalendarEvent).join(
        models.CalendarResourceBooking, models.CalendarResourceBooking.event_id == models.CalendarEvent.id
    ).filter(models.CalendarResourceBooking.resource_id == rid,
             models.CalendarEvent.start_at < normalize(end),
             models.CalendarEvent.end_at > normalize(start),
             models.CalendarEvent.blocks_availability.is_(True),
             models.CalendarEvent.status != "cancelled")
    if except_event:
        q = q.filter(models.CalendarEvent.id != except_event)
    return q.first()


def check_resource(db, resource, start, end, blocking, except_event=None):
    if not resource or not blocking:
        return
    if not resource_hours(resource, start, end):
        raise HTTPException(409, "Fuera del horario laboral del recurso")
    if resource_conflict(db, resource.id, start, end, except_event):
        raise HTTPException(409, "La persona o recurso ya está reservado en otro calendario")


def resource_map(db, events):
    ids = [e.id for e in events]
    if not ids:
        return {}
    return {r.event_id: r.resource_id for r in db.query(models.CalendarResourceBooking).filter(
        models.CalendarResourceBooking.event_id.in_(ids)).all()}


@router.get("/workspaces/{wid}/resources")
def list_resources(wid: str, db: Session = Depends(get_db), user=Depends(current_user)):
    workspace_for(db, wid, user)
    rows = db.query(models.CalendarResource).filter_by(workspace_id=wid).order_by(models.CalendarResource.name).all()
    return [{"id": r.id, "workspace_id": r.workspace_id, "name": r.name,
             "timezone": r.timezone, "weekly_hours": r.weekly_hours} for r in rows]


@router.post("/workspaces/{wid}/resources", status_code=201)
def create_resource(wid: str, form: ResourceInput, db: Session = Depends(get_db), user=Depends(current_user)):
    workspace_for(db, wid, user, edit=True)
    r = models.CalendarResource(workspace_id=wid, **form.model_dump())
    db.add(r)
    db.commit()
    return {"id": r.id, "name": r.name, "timezone": r.timezone, "weekly_hours": r.weekly_hours}


@router.patch("/workspaces/{wid}/resources/{rid}")
def edit_resource(wid: str, rid: str, form: ResourceInput, db: Session = Depends(get_db), user=Depends(current_user)):
    workspace_for(db, wid, user, edit=True)
    r = resource_for(db, wid, rid)
    for k,v in form.model_dump().items():
        setattr(r,k,v)
    db.commit()
    return {"id": r.id, "name": r.name, "timezone": r.timezone, "weekly_hours": r.weekly_hours}


@router.get("/workspaces/{wid}/resources/{rid}/availability")
def resource_availability(wid: str, rid: str, start: datetime, end: datetime,
                          db: Session = Depends(get_db), user=Depends(current_user)):
    workspace_for(db, wid, user)
    date_range(start, end)
    r = resource_for(db, wid, rid)
    rows = db.query(models.CalendarEvent).join(models.CalendarResourceBooking,
        models.CalendarResourceBooking.event_id == models.CalendarEvent.id).filter(
        models.CalendarResourceBooking.resource_id == rid,
        models.CalendarEvent.start_at < normalize(end), models.CalendarEvent.end_at > normalize(start),
        models.CalendarEvent.blocks_availability.is_(True), models.CalendarEvent.status != "cancelled"
    ).order_by(models.CalendarEvent.start_at).limit(1001).all()
    if len(rows) > 1000:
        raise HTTPException(413, "Reduce el rango")
    return {"available": resource_hours(r,start,end) and not rows,
            "inside_working_hours": resource_hours(r,start,end),
            "busy": [{"start_at": iso_utc(e.start_at), "end_at": iso_utc(e.end_at)} for e in rows]}


def audit(db, e, user, action):
    db.add(models.CalendarAudit(calendar_id=e.calendar_id, event_id=e.id, actor_id=user.id,
                                action=action, detail={"title": e.title, "start_at": e.start_at.isoformat(),
                                                       "end_at": e.end_at.isoformat(), "status": e.status}))


@router.get("/workspaces")
def list_workspaces(db: Session = Depends(get_db), user=Depends(current_user)):
    owned = db.query(models.CalendarWorkspace).filter_by(owner_id=user.id).all()
    joined = db.query(models.CalendarWorkspace).join(models.CalendarMembership).filter(
        models.CalendarMembership.user_id == user.id).all()
    return [workspace_json(ws, member_role(db, ws, user)) for ws in {ws.id: ws for ws in owned + joined}.values()]


@router.post("/workspaces", status_code=201)
def create_workspace(form: WorkspaceInput, db: Session = Depends(get_db), user=Depends(current_user)):
    ws = models.CalendarWorkspace(owner_id=user.id, name=form.name)
    db.add(ws)
    db.flush()
    # Every new company starts with its own private general-purpose calendar.
    db.add(models.PlatformCalendar(workspace_id=ws.id, name="General"))
    db.commit()
    return workspace_json(ws, "owner")


@router.patch("/workspaces/{wid}")
def rename_workspace(wid: str, form: WorkspaceInput, db: Session = Depends(get_db), user=Depends(current_user)):
    ws = workspace_for(db, wid, user, owner=True)
    ws.name = form.name
    db.commit()
    return workspace_json(ws, "owner")


@router.get("/workspaces/{wid}/members")
def list_members(wid: str, db: Session = Depends(get_db), user=Depends(current_user)):
    ws = workspace_for(db, wid, user)
    members = db.query(models.CalendarMembership, models.User).join(
        models.User, models.CalendarMembership.user_id == models.User.id
    ).filter(models.CalendarMembership.workspace_id == wid).all()
    result = [{"id": ws.owner_id, "username": db.get(models.User, ws.owner_id).email, "role": "owner"}]
    return result + [{"id": u.id, "username": u.email, "role": m.role} for m, u in members]


@router.post("/workspaces/{wid}/members", status_code=201)
def add_member(wid: str, form: MemberInput, db: Session = Depends(get_db), user=Depends(current_user)):
    ws = workspace_for(db, wid, user, owner=True)
    candidate = db.query(models.User).filter_by(email=form.username.strip().lower()).first()
    if not candidate or candidate.id == ws.owner_id:
        raise HTTPException(404, "Usuario no encontrado")
    member = db.query(models.CalendarMembership).filter_by(workspace_id=wid, user_id=candidate.id).first()
    if member:
        member.role = form.role
    else:
        db.add(models.CalendarMembership(workspace_id=wid, user_id=candidate.id, role=form.role))
    db.commit()
    return {"username": candidate.email, "role": form.role}


@router.delete("/workspaces/{wid}/members/{uid}")
def remove_member(wid: str, uid: str, db: Session = Depends(get_db), user=Depends(current_user)):
    workspace_for(db, wid, user, owner=True)
    count = db.query(models.CalendarMembership).filter_by(workspace_id=wid, user_id=uid).delete()
    if not count:
        raise HTTPException(404, "Miembro no encontrado")
    db.commit()
    return {"ok": True}


@router.get("/workspaces/{wid}/odoo-connections")
def workspace_connections(wid: str, db: Session = Depends(get_db), user=Depends(current_user)):
    ws = workspace_for(db, wid, user)
    # Members only have calendar permissions, never access to the owner's Odoo connections.
    if ws.owner_id != user.id:
        return []
    rows = db.query(models.Connection).join(models.CalendarWorkspaceConnection).filter(
        models.CalendarWorkspaceConnection.workspace_id == wid,
        models.Connection.owner_id == user.id,
    ).all()
    return [{"id": c.id, "alias": c.alias} for c in rows]


@router.post("/workspaces/{wid}/odoo-connections/{connection_id}", status_code=201)
def attach_workspace_connection(wid: str, connection_id: str, db: Session = Depends(get_db), user=Depends(current_user)):
    workspace_for(db, wid, user, owner=True)
    c = db.query(models.Connection).filter_by(id=connection_id, owner_id=user.id).first()
    if not c:
        raise HTTPException(404, "Conexión Odoo no encontrada")
    link = db.query(models.CalendarWorkspaceConnection).filter_by(workspace_id=wid, connection_id=connection_id).first()
    if not link:
        db.add(models.CalendarWorkspaceConnection(workspace_id=wid, connection_id=connection_id))
        db.commit()
    return {"workspace_id": wid, "connection_id": connection_id}


@router.delete("/workspaces/{wid}/odoo-connections/{connection_id}")
def detach_workspace_connection(wid: str, connection_id: str, db: Session = Depends(get_db), user=Depends(current_user)):
    workspace_for(db, wid, user, owner=True)
    db.query(models.CalendarWorkspaceConnection).filter_by(workspace_id=wid, connection_id=connection_id).delete()
    db.commit()
    return {"ok": True}


@router.get("/workspaces/{wid}/calendars")
def list_calendars(wid: str, db: Session = Depends(get_db), user=Depends(current_user)):
    workspace_for(db, wid, user)
    return [calendar_json(c) for c in db.query(models.PlatformCalendar).filter_by(workspace_id=wid).order_by(models.PlatformCalendar.name).all()]


@router.post("/workspaces/{wid}/calendars", status_code=201)
def create_calendar(wid: str, form: CalendarInput, db: Session = Depends(get_db), user=Depends(current_user)):
    workspace_for(db, wid, user, edit=True)
    c = models.PlatformCalendar(workspace_id=wid, **form.model_dump())
    db.add(c)
    db.commit()
    return calendar_json(c)


@router.patch("/calendars/{cid}")
def rename_calendar(cid: str, form: CalendarInput, db: Session = Depends(get_db), user=Depends(current_user)):
    c = calendar_for(db, cid, user, edit=True)
    for key, value in form.model_dump().items():
        setattr(c, key, value)
    db.commit()
    return calendar_json(c)


@router.get("/calendars/{cid}")
def detail_calendar(cid: str, db: Session = Depends(get_db), user=Depends(current_user)):
    return calendar_json(calendar_for(db, cid, user))


def date_range(start, end):
    if start.tzinfo is None or end.tzinfo is None or end <= start or end - start > timedelta(days=93):
        raise HTTPException(422, "Rango inválido (máximo 93 días, con zona horaria)")


@router.get("/calendars/{cid}/events")
def list_events(cid: str, start: datetime, end: datetime,
                db: Session = Depends(get_db), user=Depends(current_user)):
    calendar = calendar_for(db, cid, user)
    purge_past_events(db, calendar)
    date_range(start, end)
    rows = db.query(models.CalendarEvent).filter(
        models.CalendarEvent.calendar_id == cid,
        models.CalendarEvent.start_at < normalize(end),
        models.CalendarEvent.end_at > normalize(start),
    ).order_by(models.CalendarEvent.start_at).limit(1001).all()
    if len(rows) > 1000:
        raise HTTPException(413, "Demasiados eventos; reduce el rango de fechas")
    links = resource_map(db, rows)
    return [event_json(e, links.get(e.id)) for e in rows]


@router.get("/calendars/{cid}/availability")
def availability(cid: str, start: datetime, end: datetime,
                 db: Session = Depends(get_db), user=Depends(current_user)):
    calendar_for(db, cid, user)
    date_range(start, end)
    rows = db.query(models.CalendarEvent).filter(
        models.CalendarEvent.calendar_id == cid,
        models.CalendarEvent.start_at < normalize(end),
        models.CalendarEvent.end_at > normalize(start),
        models.CalendarEvent.blocks_availability.is_(True),
        models.CalendarEvent.status != "cancelled",
    ).order_by(models.CalendarEvent.start_at).limit(1001).all()
    if len(rows) > 1000:
        raise HTTPException(413, "Demasiados eventos; reduce el rango de fechas")
    # Do not disclose private event descriptions via free/busy endpoint.
    return {"available": not rows, "busy": [{"start_at": iso_utc(e.start_at), "end_at": iso_utc(e.end_at)} for e in rows]}


@router.post("/calendars/{cid}/events", status_code=201)
def create_event(cid: str, form: RecurringInput, db: Session = Depends(get_db), user=Depends(current_user)):
    return create_event_core(cid, form, db, user)


def create_event_core(cid, form, db, user, *, agent_credential_id=None, agent_fingerprint=None):
    """Shared atomic event creation: agent ownership and audit commit with the event."""
    c = calendar_for(db, cid, user, edit=True)
    lock_calendar(db, cid)
    resource = resource_for(db, c.workspace_id, form.resource_id)
    if resource:
        lock_resource(db, resource.id)
    if form.request_key:
        existing = db.query(models.CalendarEvent).filter_by(calendar_id=cid, request_key=form.request_key).first()
        if existing:
            if agent_credential_id is not None:
                link = db.get(models.CalendarAgentEvent, existing.id)
                if not link or link.credential_id != agent_credential_id or link.request_fingerprint != agent_fingerprint:
                    raise HTTPException(409, "La clave de solicitud ya se utilizó con datos diferentes")
            return event_json(existing, resource_map(db, [existing]).get(existing.id))
    # Daily/weekly repeat uses wall-clock local time: keep appointments at 09:00
    # across daylight-saving changes rather than shifting an hour in winter.
    localzone = ZoneInfo(c.timezone)
    local_start = form.start_at.astimezone(localzone)
    duration = normalize(form.end_at) - normalize(form.start_at)
    until = form.until.astimezone(localzone) if form.until else None
    series = str(uuid.uuid4()) if form.repeat != "none" else None
    values = form.model_dump(exclude={"repeat", "until", "resource_id"})
    created = []
    current = local_start
    while True:
        instant_start = normalize(current)
        instant_end = instant_start + duration
        blocking = form.blocks_availability and form.status != "cancelled"
        check_resource(db, resource, instant_start, instant_end, blocking)
        if blocking and conflict(db, cid, instant_start, instant_end):
            raise HTTPException(409, "El horario coincide con otro evento que bloquea disponibilidad")
        data = dict(values)
        data.update(calendar_id=cid, created_by=user.id, start_at=instant_start, end_at=instant_end,
                    title=form.title.strip(), series_id=series,
                    request_key=form.request_key if not created else None)
        e = models.CalendarEvent(**data)
        db.add(e)
        db.flush()
        if resource:
            db.add(models.CalendarResourceBooking(event_id=e.id, resource_id=resource.id))
        audit(db, e, user, "created")
        if agent_credential_id:
            db.add(models.CalendarAgentEvent(event_id=e.id,
                credential_id=agent_credential_id, request_fingerprint=agent_fingerprint))
            db.add(models.CalendarAudit(calendar_id=cid, event_id=e.id,
                actor_id=None, action="agent_create",
                detail={"credential_id": agent_credential_id, "source": "agent_api"}))
        created.append(e)
        if form.repeat == "none":
            break
        current = current + timedelta(days=1 if form.repeat == "daily" else 7)
        if current > until or len(created) >= 366:
            break
    db.commit()
    result = event_json(created[0], resource.id if resource else None)
    result["occurrences_created"] = len(created)
    return result


@router.get("/calendars/{cid}/events/{eid}")
def detail_event(cid: str, eid: str, db: Session = Depends(get_db), user=Depends(current_user)):
    e = event_for(db, cid, eid, user)
    return event_json(e, resource_map(db, [e]).get(e.id))


@router.patch("/calendars/{cid}/events/{eid}")
def update_event(cid: str, eid: str, form: EventEdit, scope: Literal["single", "following", "all"] = "single",
                 db: Session = Depends(get_db), user=Depends(current_user)):
    return update_event_core(cid, eid, form, scope, db, user)


def update_event_core(cid, eid, form, scope, db, user, *, agent_credential_id=None, agent_action="agent_update"):
    """Shared transaction: availability, event and agent audit are committed together."""
    c = calendar_for(db, cid, user, edit=True)
    lock_calendar(db, cid)
    e = event_for(db, cid, eid, user, edit=True)
    changes = form.model_dump(exclude_unset=True)
    if any(v is None for k, v in changes.items() if k not in ("reminder_minutes", "resource_id")):
        raise HTTPException(422, "No se permite un valor nulo")
    if "title" in changes and not changes["title"].strip():
        raise HTTPException(422, "El título es obligatorio")
    for key in ("start_at", "end_at"):
        if key in changes and changes[key].tzinfo is None:
            raise HTTPException(422, "Las fechas requieren zona horaria")
    events = [e]
    if scope != "single":
        if not e.series_id:
            raise HTTPException(422, "Este evento no pertenece a una serie")
        q = db.query(models.CalendarEvent).filter_by(calendar_id=cid, series_id=e.series_id)
        if scope == "following":
            q = q.filter(models.CalendarEvent.start_at >= e.start_at)
        events = q.order_by(models.CalendarEvent.start_at).all()
    links = resource_map(db, events)
    target = changes.pop("resource_id", None) if "resource_id" in changes else None
    changed_resource = "resource_id" in form.model_fields_set
    # Lock affected resources in deterministic order to avoid cross-calendar deadlocks.
    resource_ids = {v for v in links.values() if v}
    if changed_resource and target:
        resource_ids.add(target)
    resources = {rid: resource_for(db, c.workspace_id, rid) for rid in resource_ids}
    for rid in sorted(resource_ids):
        lock_resource(db, rid)
    delta = normalize(changes["start_at"]) - normalize(e.start_at) if "start_at" in changes else timedelta()
    duration = normalize(changes["end_at"]) - normalize(changes.get("start_at", e.start_at)) if "end_at" in changes else None
    # Validate entire series before touching any row. DB transaction rolls back on conflicts.
    proposed = []
    for row in events:
        start = normalize(row.start_at) + delta
        end = start + (duration if duration is not None else normalize(row.end_at)-normalize(row.start_at))
        if end <= start or end-start > timedelta(days=30):
            raise HTTPException(422, "Intervalo de fechas inválido")
        rid = target if changed_resource else links.get(row.id)
        resource = resources.get(rid)
        blocking = changes.get("blocks_availability", row.blocks_availability) and changes.get("status", row.status) != "cancelled"
        check_resource(db, resource, start, end, blocking, row.id)
        if blocking and conflict(db, cid, start, end, row.id):
            raise HTTPException(409, "El horario coincide con otro evento")
        proposed.append((row, start, end, rid))
    # Also reject collisions created between moved occurrences in the same batch.
    for i, (_,a,b,rid) in enumerate(proposed):
        if not (changes.get("blocks_availability", proposed[i][0].blocks_availability)
                and changes.get("status", proposed[i][0].status) != "cancelled"):
            continue
        for other,x,y,other_rid in proposed[:i]:
            if x < b and y > a and (rid and rid == other_rid or other.calendar_id == cid):
                raise HTTPException(409, "Los eventos de la serie se solapan")
    for row, start, end, rid in proposed:
        for k,v in changes.items():
            if k not in ("start_at", "end_at"):
                setattr(row,k,v)
        row.start_at = start
        row.end_at = end
        if changed_resource:
            booking = db.query(models.CalendarResourceBooking).filter_by(event_id=row.id).first()
            if booking and rid:
                booking.resource_id = rid
            elif booking:
                db.delete(booking)
            elif rid:
                db.add(models.CalendarResourceBooking(event_id=row.id, resource_id=rid))
        audit(db, row, user, "updated")
        if agent_credential_id:
            db.add(models.CalendarAudit(calendar_id=cid, event_id=row.id, actor_id=None,
                action=agent_action,
                detail={"credential_id": agent_credential_id, "source": "agent_api"}))
    db.commit()
    result = event_json(e, target if changed_resource else links.get(e.id))
    result["occurrences_updated"] = len(events)
    return result


@router.delete("/calendars/{cid}/events/{eid}")
def delete_event(cid: str, eid: str, scope: Literal["single", "following", "all"] = "single",
                 db: Session = Depends(get_db), user=Depends(current_user)):
    calendar_for(db, cid, user, edit=True)
    lock_calendar(db, cid)
    e = event_for(db, cid, eid, user, edit=True)
    events = [e]
    if scope != "single":
        if not e.series_id:
            raise HTTPException(422, "Este evento no pertenece a una serie")
        q = db.query(models.CalendarEvent).filter_by(calendar_id=cid, series_id=e.series_id)
        if scope == "following":
            q = q.filter(models.CalendarEvent.start_at >= e.start_at)
        events = q.all()
    for item in events:
        audit(db, item, user, "deleted")
        db.query(models.CalendarResourceBooking).filter_by(event_id=item.id).delete()
        db.delete(item)
    db.commit()
    return {"ok": True, "occurrences_deleted": len(events)}


@router.get("/calendar-reminders")
def upcoming_reminders(days: int = Query(default=7, ge=1, le=30),
                       db: Session = Depends(get_db), user=Depends(current_user)):
    """In-app reminders for the current authenticated user; not push/email alerts."""
    owned = [w.id for w in db.query(models.CalendarWorkspace.id).filter_by(owner_id=user.id).all()]
    shared = [m.workspace_id for m in db.query(models.CalendarMembership.workspace_id).filter_by(user_id=user.id).all()]
    allowed = set(owned + shared)
    if not allowed:
        return {"items": [], "truncated": False}
    calendars = [c.id for c in db.query(models.PlatformCalendar.id).filter(
        models.PlatformCalendar.workspace_id.in_(allowed)).all()]
    if not calendars:
        return {"items": [], "truncated": False}
    present = models.now()
    # Read a bounded horizon; an alert can be advanced by up to seven days.
    rows = db.query(models.CalendarEvent).filter(
        models.CalendarEvent.calendar_id.in_(calendars),
        models.CalendarEvent.status != "cancelled",
        models.CalendarEvent.start_at >= present - timedelta(days=1),
        models.CalendarEvent.start_at < present + timedelta(days=days + 7),
        or_(models.CalendarEvent.kind == "reminder", models.CalendarEvent.reminder_minutes.isnot(None)),
    ).order_by(models.CalendarEvent.start_at).limit(2001).all()
    reminders = []
    for e in rows:
        due = e.start_at.replace(tzinfo=timezone.utc) if e.start_at.tzinfo is None else e.start_at
        due = due - timedelta(minutes=e.reminder_minutes or 0)
        if present - timedelta(days=1) <= due < present + timedelta(days=days):
            reminders.append({"event_id": e.id, "calendar_id": e.calendar_id,
                              "title": e.title, "start_at": iso_utc(e.start_at),
                              "due_at": due.isoformat()})
    reminders.sort(key=lambda r: r["due_at"])
    return {"items": reminders[:20], "truncated": len(rows) > 2000 or len(reminders) > 20}


@router.get("/calendars/{cid}/audit")
def event_audit(cid: str, db: Session = Depends(get_db), user=Depends(current_user)):
    calendar_for(db, cid, user)
    rows = db.query(models.CalendarAudit).filter_by(calendar_id=cid).order_by(models.CalendarAudit.at.desc()).limit(100).all()
    return [{"event_id": r.event_id, "action": r.action, "at": r.at.isoformat(), "actor_id": r.actor_id} for r in rows]
