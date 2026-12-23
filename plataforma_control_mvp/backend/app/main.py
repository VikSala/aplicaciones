from contextlib import asynccontextmanager
from fastapi import FastAPI, Depends, HTTPException, Response, Request
from sqlalchemy.orm import Session
from sqlalchemy import desc, text
from app.config import settings
from app.db import init_db, get_db, engine
from app import models, schemas
from app.security import current_user, set_session, clear_session, hash_password, verify_password, digest, encrypt, decrypt
from app.odoo import OdooReader, OdooError, relation_id, validate_odoo_url
from app.metrics import currency_symbols
from app.project_profitability import normalize_panel
from app.models import now
from app.calendar_api import router as calendar_router
from app.calendar_delivery import router as calendar_delivery_router
from app.calendar_integrations import router as calendar_integrations_router
from app.temporal import period_metrics, PeriodRequestError
from app.history import history_points
from app.alerts import ALERT_METRICS, OPERATORS, evaluate_rules, event_json, rule_json
from app.export import make_csv
from app.notifications import (pref_json, delivery_json, email_address, mail_ready, queue_test)
from datetime import date, timedelta
from typing import Literal

@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(title="Plataforma de Control", version="1.0.4", docs_url=None, redoc_url=None, lifespan=lifespan)

CONTROL_IMAGE_KEY = "_control_image_data"


def username_normalize(value):
    # Preserve DNI/alias/email: case insensitive, no format requirement.
    # The existing database 'email' column acts as the login identifier for
    # backwards compatibility (no destructive migration of user accounts).
    return str(value).strip().casefold()


def user_json(user):
    return {"id": user.id, "username": user.email, "display_name": user.display_name}


def connection_json(c):
    return {"id": c.id, "alias": c.alias, "url": c.url, "database": c.database, "login": c.login}


def split_control_payload(options):
    payload = dict(options or {})
    image_data = payload.pop(CONTROL_IMAGE_KEY, None)
    return payload, image_data if isinstance(image_data, str) else None


def compose_control_options(options, image_data):
    payload = dict(options or {})
    if image_data:
        payload[CONTROL_IMAGE_KEY] = image_data
    else:
        payload.pop(CONTROL_IMAGE_KEY, None)
    return payload


def control_json(c):
    options, image_data = split_control_payload(c.options)
    return {"id": c.id, "connection_id": c.connection_id, "kind": c.kind, "title": c.title,
            "company_id": c.company_id, "options": options, "position": c.position, "image_data": image_data}


def own(db, model, owner_id, record_id):
    obj = db.query(model).filter(model.id == record_id, model.owner_id == owner_id).first()
    if obj is None:
        raise HTTPException(404, "No encontrado")
    return obj


@app.middleware("http")
async def protective_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer" if request.url.path.startswith("/api/v1/calendar-feeds/") else "same-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if request.url.path.startswith("/api/v1/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/api/v1/health")
def health():
    """Liveness: application server process responds; does not imply DB is ready."""
    return {"status": "ok", "version": "1.0.2"}


@app.get("/api/v1/ready")
def readiness():
    """Readiness: check DB without exposing credentials or exception contents."""
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception:
        raise HTTPException(503, "Base de datos no disponible") from None
    return {"status": "ready"}


@app.post("/api/v1/auth/register")
def register(form: schemas.RegisterIn, response: Response, db: Session = Depends(get_db)):
    if not settings.signup_invite_code or digest(form.invite_code) != digest(settings.signup_invite_code):
        raise HTTPException(403, "Registro mediante invitación no habilitado o código inválido")
    username = username_normalize(form.username)
    if not username:
        raise HTTPException(400, "Indica un nombre de usuario")
    if not form.display_name.strip():
        raise HTTPException(400, "Indica un nombre para mostrar")
    if db.query(models.User).filter_by(email=username).first():
        raise HTTPException(409, "Ya existe una cuenta con ese usuario")
    u = models.User(email=username, display_name=form.display_name.strip(), password_hash=hash_password(form.password))
    db.add(u)
    db.commit()
    set_session(response, db, u)
    return user_json(u)


@app.post("/api/v1/auth/login")
def login(form: schemas.LoginIn, response: Response, db: Session = Depends(get_db)):
    u = db.query(models.User).filter_by(email=username_normalize(form.username)).first()
    if u is None or not verify_password(form.password, u.password_hash):
        raise HTTPException(401, "Credenciales inválidas")
    set_session(response, db, u)
    return user_json(u)


@app.post("/api/v1/auth/logout")
def logout(response: Response, request: Request, db: Session = Depends(get_db), user=Depends(current_user)):
    token = request.cookies.get("control_session")
    db.query(models.Session).filter_by(owner_id=user.id, token_hash=digest(token)).delete()
    db.commit()
    clear_session(response)
    return {"ok": True}


@app.get("/api/v1/me")
def me(user=Depends(current_user)):
    return user_json(user)


@app.get("/api/v1/odoo-connections")
def connections(db: Session = Depends(get_db), user=Depends(current_user)):
    return [connection_json(c) for c in db.query(models.Connection).filter_by(owner_id=user.id).order_by(models.Connection.alias).all()]


@app.post("/api/v1/odoo-connections", status_code=201)
def add_connection(form: schemas.ConnectionIn, db: Session = Depends(get_db), user=Depends(current_user)):
    try:
        url = validate_odoo_url(form.url)
        secret = encrypt(form.password)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(400, str(exc)) from None
    c = models.Connection(owner_id=user.id, alias=form.alias.strip(), url=url, database=form.database.strip(),
                          login=form.login.strip(), password_ciphertext=secret)
    db.add(c)
    db.commit()
    return connection_json(c)


@app.post("/api/v1/odoo-connections/{cid}/test")
def test_connection(cid: str, db: Session = Depends(get_db), user=Depends(current_user)):
    c = own(db, models.Connection, user.id, cid)
    try:
        reader = OdooReader(c.url, c.database, c.login, decrypt(c.password_ciphertext)).authenticate()
        return {"ok": True, "uid": reader.uid, "accessible_company_ids": sorted(reader.company_ids)}
    except (OdooError, ValueError, RuntimeError) as exc:
        raise HTTPException(400, str(exc)) from None


@app.delete("/api/v1/odoo-connections/{cid}")
def delete_connection(cid: str, db: Session = Depends(get_db), user=Depends(current_user)):
    c = own(db, models.Connection, user.id, cid)
    if db.query(models.Control).filter_by(connection_id=c.id).first():
        raise HTTPException(409, "Elimina las tarjetas vinculadas antes de borrar la conexión")
    db.query(models.CalendarWorkspaceConnection).filter_by(connection_id=c.id).delete()
    db.query(models.SourceReadCache).filter_by(owner_id=user.id, connection_id=c.id).delete()
    db.delete(c)
    db.commit()
    return {"ok": True}


@app.get("/api/v1/controls")
def controls(db: Session = Depends(get_db), user=Depends(current_user)):
    return [control_json(c) for c in db.query(models.Control).filter_by(owner_id=user.id).order_by(models.Control.position, models.Control.created_at).all()]


def validate_control_config(kind, options):
    clean_options, _image = split_control_payload(options)
    allowed = {"ecommerce": {"product_id", "category_id"}, "installations": {"project_id"},
               "remote_work": {"assignee_user_id", "employee_id", "project_id"}}
    if type(clean_options) is not dict or any(key not in allowed[kind] for key in clean_options):
        raise HTTPException(400, "Opciones no admitidas para este tipo de control")
    if any(type(value) is not int or value <= 0 for value in clean_options.values()):
        raise HTTPException(400, "Los filtros de Odoo deben ser IDs enteros positivos")


def owner_controls(db, owner_id):
    return db.query(models.Control).filter_by(owner_id=owner_id).order_by(
        models.Control.position, models.Control.created_at, models.Control.id).all()


def set_control_positions(db, ordered):
    for position, control in enumerate(ordered):
        control.position = position


def enqueue_control_job(db, c):
    # SQLAlchemy column defaults are assigned at flush; a newly added card
    # has no UUID until then, even though it already belongs to the session.
    db.flush()
    db.add(models.SyncJob(owner_id=c.owner_id, control_id=c.id))


@app.get("/api/v1/odoo-connections/{cid}/catalog")
def connection_catalog(cid: str, company_id: int | None = None,
                       kind: Literal["ecommerce", "installations", "remote_work"] = "ecommerce",
                       db: Session = Depends(get_db),
                       user=Depends(current_user)):
    if company_id is not None and company_id <= 0:
        raise HTTPException(400, "Compañía inválida")
    c = own(db, models.Connection, user.id, cid)
    try:
        reader = OdooReader(c.url, c.database, c.login, decrypt(c.password_ciphertext)).authenticate()
        return reader.catalog(company_id, kind=kind)
    except (OdooError, ValueError, RuntimeError) as exc:
        raise HTTPException(502, str(exc)) from None


@app.get('/api/v1/odoo-connections/{cid}/ecommerce-options')
def ecommerce_options(cid: str, model: Literal['products', 'categories'], query: str = '',
                      company_id: int | None = None, db: Session = Depends(get_db),
                      user=Depends(current_user)):
    if company_id is not None and company_id <= 0:
        raise HTTPException(400, 'Compañía inválida')
    if len(query) > 80:
        raise HTTPException(422, 'Consulta demasiado larga')
    conn = own(db, models.Connection, user.id, cid)
    try:
        reader = OdooReader(conn.url, conn.database, conn.login,
                            decrypt(conn.password_ciphertext)).authenticate()
        return reader.ecommerce_options(model, query, company_id)
    except (OdooError, ValueError, RuntimeError) as exc:
        raise HTTPException(502, str(exc)) from None


@app.post("/api/v1/controls", status_code=201)
def add_control(form: schemas.ControlIn, db: Session = Depends(get_db), user=Depends(current_user)):
    own(db, models.Connection, user.id, form.connection_id)
    if not form.title.strip():
        raise HTTPException(400, "Indica un nombre para el control")
    validate_control_config(form.kind, form.options)
    existing = owner_controls(db, user.id)
    c = models.Control(owner_id=user.id, connection_id=form.connection_id, title=form.title.strip(),
                       kind=form.kind, company_id=form.company_id, options=compose_control_options(form.options, form.image_data),
                       position=len(existing))
    db.add(c)
    enqueue_control_job(db, c)
    db.commit()
    return control_json(c)


@app.patch("/api/v1/controls/{cid}")
def update_control(cid: str, form: schemas.ControlUpdate, db: Session = Depends(get_db), user=Depends(current_user)):
    c = own(db, models.Control, user.id, cid)
    fields = form.model_dump(exclude_unset=True)
    if "title" in fields and (not isinstance(fields["title"], str) or not fields["title"].strip()):
        raise HTTPException(400, "Indica un nombre para el control")
    for required in ("kind", "connection_id", "options", "position"):
        if required in fields and fields[required] is None:
            raise HTTPException(400, f"El campo {required} no puede ser nulo")
    connection_id = fields.get("connection_id", c.connection_id)
    own(db, models.Connection, user.id, connection_id)
    kind = fields.get("kind", c.kind)
    current_options, current_image = split_control_payload(c.options or {})
    options = fields.get("options", current_options)
    image_data = fields.get("image_data", current_image)
    validate_control_config(kind, options)
    source_changed = any([
        kind != c.kind,
        connection_id != c.connection_id,
        fields.get("company_id", c.company_id) != c.company_id,
        options != current_options,
    ])
    kind_changed = kind != c.kind
    if source_changed:
        running = db.query(models.SyncJob).filter_by(owner_id=user.id, control_id=c.id, state="running").first()
        if running:
            raise HTTPException(409, "La tarjeta está sincronizando. Reintenta cuando termine.")
        db.query(models.SyncJob).filter_by(owner_id=user.id, control_id=c.id, state="pending").delete()
        db.query(models.Snapshot).filter_by(owner_id=user.id, control_id=c.id).delete()
        db.query(models.AlertEvent).filter_by(owner_id=user.id, control_id=c.id).delete()
        if kind_changed:
            db.query(models.AlertRule).filter_by(owner_id=user.id, control_id=c.id).delete()
    for key in ("title", "kind", "connection_id", "company_id"):
        if key in fields:
            setattr(c, key, fields[key].strip() if key == "title" else fields[key])
    if "options" in fields or "image_data" in fields:
        c.options = compose_control_options(options, image_data)
    if "position" in fields:
        ordered = [item for item in owner_controls(db, user.id) if item.id != cid]
        ordered.insert(min(fields["position"], len(ordered)), c)
        set_control_positions(db, ordered)
    if source_changed:
        enqueue_control_job(db, c)
    db.commit()
    return control_json(c)


@app.post("/api/v1/controls/{cid}/duplicate", status_code=201)
def duplicate_control(cid: str, db: Session = Depends(get_db), user=Depends(current_user)):
    c = own(db, models.Control, user.id, cid)
    own(db, models.Connection, user.id, c.connection_id)
    existing = owner_controls(db, user.id)
    title = f"Copia de {c.title}"
    if len(title) > 150:
        title = title[:150].rstrip()
    new = models.Control(owner_id=user.id, connection_id=c.connection_id,
                         title=title, kind=c.kind, company_id=c.company_id,
                         options=dict(c.options or {}), position=len(existing))
    db.add(new)
    ordered = existing[:existing.index(c) + 1] + [new] + existing[existing.index(c) + 1:]
    set_control_positions(db, ordered)
    enqueue_control_job(db, new)
    db.commit()
    return control_json(new)


@app.put("/api/v1/controls/order")
def reorder_controls(form: schemas.ControlOrderIn, db: Session = Depends(get_db), user=Depends(current_user)):
    existing = owner_controls(db, user.id)
    if len(form.ids) != len(existing) or len(set(form.ids)) != len(existing) or {c.id for c in existing} != set(form.ids):
        raise HTTPException(400, "Envía todos y solo los IDs de tus tarjetas, sin repetir")
    mapping = {c.id: c for c in existing}
    set_control_positions(db, [mapping[cid] for cid in form.ids])
    db.commit()
    return [control_json(mapping[cid]) for cid in form.ids]


@app.delete("/api/v1/controls/{cid}")
def delete_control(cid: str, db: Session = Depends(get_db), user=Depends(current_user)):
    c = own(db, models.Control, user.id, cid)
    db.query(models.SyncJob).filter_by(control_id=cid, owner_id=user.id).delete()
    db.query(models.AlertEvent).filter_by(control_id=cid, owner_id=user.id).delete()
    db.query(models.AlertRule).filter_by(control_id=cid, owner_id=user.id).delete()
    db.query(models.Snapshot).filter_by(control_id=cid, owner_id=user.id).delete()
    db.delete(c)
    db.flush()
    set_control_positions(db, owner_controls(db, user.id))
    db.commit()
    return {"ok": True}


@app.post("/api/v1/controls/{cid}/sync", status_code=202)
def sync(cid: str, db: Session = Depends(get_db), user=Depends(current_user)):
    own(db, models.Control, user.id, cid)
    pending = db.query(models.SyncJob).filter(models.SyncJob.control_id == cid,
                                              models.SyncJob.state.in_(["pending", "running"])).first()
    if pending:
        return {"job_id": pending.id, "status": pending.state}
    job = models.SyncJob(owner_id=user.id, control_id=cid)
    db.add(job)
    db.commit()
    return {"job_id": job.id, "status": "pending"}


@app.get("/api/v1/controls/{cid}/metrics")
def metrics(cid: str, db: Session = Depends(get_db), user=Depends(current_user)):
    own(db, models.Control, user.id, cid)
    snapshot = db.query(models.Snapshot).filter_by(owner_id=user.id, control_id=cid).order_by(desc(models.Snapshot.observed_at)).first()
    return {"observed_at": snapshot.observed_at.isoformat() if snapshot else None,
            "metrics": snapshot.payload if snapshot else None}


@app.get("/api/v1/controls/{cid}/projects/{project_id}/profitability")
def project_profitability(cid: str, project_id: int, response: Response, db: Session = Depends(get_db),
                          user=Depends(current_user)):
    """On-demand profitability straight from Odoo's current project dashboard.

    No caching in snapshots or DB: opening a project fetches current Odoo values.
    Both control and connection ownership are validated before using credentials.
    """
    response.headers["Cache-Control"] = "no-store"
    control = own(db, models.Control, user.id, cid)
    if control.kind != "installations":
        raise HTTPException(404, "Esta tarjeta no contiene proyectos de instalaciones")
    if project_id <= 0:
        raise HTTPException(404, "Proyecto no encontrado")
    snapshot = db.query(models.Snapshot).filter_by(
        owner_id=user.id, control_id=cid).order_by(desc(models.Snapshot.observed_at)).first()
    if not snapshot or not any(
        type(row) is dict and row.get("project_id") == project_id and row.get("active", True)
        for row in (snapshot.payload.get("details") or [])
    ):
        raise HTTPException(404, "Proyecto no disponible en esta tarjeta")
    connection = own(db, models.Connection, user.id, control.connection_id)
    try:
        reader = OdooReader(connection.url, connection.database, connection.login,
                            decrypt(connection.password_ciphertext)).authenticate()
        panel = reader.project_panel_data(project_id, company_id=control.company_id)
        cid_odoo = panel.get("currency_id") if isinstance(panel, dict) else None
        symbol_map = currency_symbols(reader, [relation_id(cid_odoo)], control.company_id)
        return normalize_panel(panel, symbol_map)
    except (OdooError, ValueError, RuntimeError) as exc:
        raise HTTPException(502, str(exc)) from None


@app.get("/api/v1/controls/{cid}/period")
def period(cid: str, start: date, end: date,
           compare: Literal["none", "previous", "year"] = "previous",
           channel: Literal["all", "web", "manual"] = "all",
           db: Session = Depends(get_db), user=Depends(current_user)):
    control = own(db, models.Control, user.id, cid)
    snapshot = db.query(models.Snapshot).filter_by(owner_id=user.id, control_id=cid).order_by(desc(models.Snapshot.observed_at)).first()
    if not snapshot:
        return {"available": False, "reason": "sin_sincronizacion"}
    try:
        return period_metrics(snapshot.payload, start, end, compare=compare, channel=channel)
    except PeriodRequestError as exc:
        raise HTTPException(422, str(exc)) from None


@app.get("/api/v1/controls/{cid}/history")
def control_history(cid: str, days: int = 30, channel: Literal["all", "web", "manual"] = "all",
                    db: Session = Depends(get_db), user=Depends(current_user)):
    """Observed indicator evolution (not an Odoo event history)."""
    control = own(db, models.Control, user.id, cid)
    if control.kind != 'ecommerce' and channel != 'all':
        raise HTTPException(422, 'El filtro de canal solo se admite en E-Commerce')
    if not (1 <= days <= 365):
        raise HTTPException(422, "El período permitido es de 1 a 365 días")
    return {"days": days, "type": "snapshots_observados", "points": history_points(
        db, owner_id=user.id, control_id=cid, days=days, channel=channel)}


@app.get("/api/v1/controls/{cid}/sync-status")
def sync_status(cid: str, db: Session = Depends(get_db), user=Depends(current_user)):
    own(db, models.Control, user.id, cid)
    job = db.query(models.SyncJob).filter_by(owner_id=user.id, control_id=cid).order_by(desc(models.SyncJob.created_at)).first()
    return {"state": job.state if job else "not_started", "job_id": job.id if job else None,
            "error_code": job.error_code if job else None,
            "ended_at": job.ended_at.isoformat() if job and job.ended_at else None}


@app.get("/api/v1/controls/{cid}/alert-rules")
def alert_rules(cid: str, db: Session = Depends(get_db), user=Depends(current_user)):
    control = own(db, models.Control, user.id, cid)
    return {"available_metrics": ALERT_METRICS[control.kind],
            "rules": [rule_json(rule) for rule in db.query(models.AlertRule).filter_by(
                owner_id=user.id, control_id=cid).order_by(models.AlertRule.created_at).all()]}


@app.post("/api/v1/controls/{cid}/alert-rules", status_code=201)
def create_alert_rule(cid: str, form: schemas.AlertRuleIn,
                      db: Session = Depends(get_db), user=Depends(current_user)):
    control = own(db, models.Control, user.id, cid)
    if form.metric_code not in ALERT_METRICS[control.kind]:
        raise HTTPException(422, "La métrica no admite alertas en esta tarjeta")
    existing = db.query(models.AlertRule).filter_by(owner_id=user.id, control_id=cid).count()
    if existing >= 20:
        raise HTTPException(409, "Máximo 20 reglas por tarjeta")
    rule = models.AlertRule(owner_id=user.id, control_id=cid,
                            metric_code=form.metric_code, operator=form.operator,
                            threshold=form.threshold, severity=form.severity)
    db.add(rule)
    db.flush()
    latest = db.query(models.Snapshot).filter_by(owner_id=user.id, control_id=cid).order_by(
        desc(models.Snapshot.observed_at)).first()
    if latest:
        evaluate_rules(db, control, latest.payload, rules=[rule])
    db.commit()
    return rule_json(rule)


@app.delete("/api/v1/controls/{cid}/alert-rules/{rid}")
def delete_alert_rule(cid: str, rid: str, db: Session = Depends(get_db), user=Depends(current_user)):
    own(db, models.Control, user.id, cid)
    rule = db.query(models.AlertRule).filter_by(owner_id=user.id, control_id=cid, id=rid).first()
    if not rule:
        raise HTTPException(404, "Regla no encontrada")
    db.query(models.AlertEvent).filter_by(owner_id=user.id, control_id=cid, rule_id=rid).delete()
    db.delete(rule)
    db.commit()
    return {"ok": True}


@app.get("/api/v1/controls/{cid}/alerts")
def list_alerts(cid: str, db: Session = Depends(get_db), user=Depends(current_user)):
    own(db, models.Control, user.id, cid)
    rules = db.query(models.AlertRule).filter_by(owner_id=user.id, control_id=cid).all()
    by_id = {rule.id: rule for rule in rules}
    events = db.query(models.AlertEvent).filter_by(owner_id=user.id, control_id=cid).order_by(
        desc(models.AlertEvent.opened_at)).limit(100).all()
    result = []
    for event in events:
        rule = by_id.get(event.rule_id)
        if rule:
            result.append({**event_json(event), "metric_code": rule.metric_code,
                           "operator": rule.operator, "threshold": rule.threshold,
                           "severity": rule.severity})
    unread = db.query(models.AlertEvent).filter_by(owner_id=user.id, control_id=cid,
                  resolved_at=None, acknowledged_at=None).count()
    return {"events": result, "unacknowledged_open": unread}


@app.post("/api/v1/controls/{cid}/alerts/{eid}/acknowledge")
def acknowledge_alert(cid: str, eid: str, db: Session = Depends(get_db), user=Depends(current_user)):
    own(db, models.Control, user.id, cid)
    event = db.query(models.AlertEvent).filter_by(owner_id=user.id, control_id=cid, id=eid).first()
    if not event:
        raise HTTPException(404, "Aviso no encontrado")
    if event.acknowledged_at is None:
        event.acknowledged_at = now()
        db.commit()
    return event_json(event)


@app.get("/api/v1/controls/{cid}/export")
def export_metrics(cid: str, channel: Literal["all", "web", "manual"] = "all",
                   db: Session = Depends(get_db), user=Depends(current_user)):
    control = own(db, models.Control, user.id, cid)
    snapshot = db.query(models.Snapshot).filter_by(owner_id=user.id, control_id=cid).order_by(
        desc(models.Snapshot.observed_at)).first()
    if not snapshot:
        raise HTTPException(409, "Sin datos: sincroniza la tarjeta antes de exportar")
    if control.kind != 'ecommerce' and channel != 'all':
        raise HTTPException(422, 'Filtro de canal no admitido en este control')
    return make_csv(snapshot.payload, snapshot.observed_at, cid, channel=channel)


@app.get("/api/v1/notification-preferences")
def notification_preferences(db: Session = Depends(get_db), user=Depends(current_user)):
    return pref_json(db.get(models.NotificationPreference, user.id))


@app.put("/api/v1/notification-preferences")
def update_notification_preferences(form: schemas.NotificationPreferencesIn,
                                    db: Session = Depends(get_db), user=Depends(current_user)):
    try:
        recipient = email_address(form.recipient_email)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    if (form.alerts_enabled or form.digest_frequency != "none") and not recipient:
        raise HTTPException(422, "Indica un correo destinatario antes de activar los envíos")
    pref = db.get(models.NotificationPreference, user.id)
    if pref is None:
        pref = models.NotificationPreference(owner_id=user.id)
        db.add(pref)
    pref.recipient_email = recipient
    pref.alerts_enabled = form.alerts_enabled
    pref.minimum_severity = form.minimum_severity
    pref.digest_frequency = form.digest_frequency
    pref.digest_hour = form.digest_hour
    db.commit()
    return pref_json(pref)


@app.post("/api/v1/notification-test", status_code=202)
def send_notification_test(db: Session = Depends(get_db), user=Depends(current_user)):
    pref = db.get(models.NotificationPreference, user.id)
    if not pref or not pref.recipient_email:
        raise HTTPException(409, "Guarda antes el correo destinatario en Configuración")
    if not mail_ready():
        raise HTTPException(409, "SMTP no configurado en el servidor")
    recent = db.query(models.NotificationDelivery).filter(
        models.NotificationDelivery.owner_id == user.id,
        models.NotificationDelivery.kind == "test",
        models.NotificationDelivery.created_at >= now() - timedelta(hours=1)).count()
    if recent >= 3:
        raise HTTPException(429, "Máximo 3 correos de prueba por hora")
    job = queue_test(db, pref)
    db.commit()
    return {"queued": True, "delivery_id": job.id}


@app.get("/api/v1/notification-deliveries")
def notification_deliveries(db: Session = Depends(get_db), user=Depends(current_user)):
    rows = db.query(models.NotificationDelivery).filter_by(owner_id=user.id).order_by(
        desc(models.NotificationDelivery.created_at)).limit(40).all()
    return [delivery_json(d) for d in rows]


@app.get("/api/v1/alerts")
def global_alerts(db: Session = Depends(get_db), user=Depends(current_user)):
    """Global inbox includes only the owner's unresolved alerts, ordered most recent first."""
    rows = (db.query(models.AlertEvent, models.AlertRule, models.Control)
        .join(models.AlertRule, models.AlertEvent.rule_id == models.AlertRule.id)
        .join(models.Control, models.AlertEvent.control_id == models.Control.id)
        .filter(models.AlertEvent.owner_id == user.id, models.AlertRule.owner_id == user.id,
                models.Control.owner_id == user.id, models.AlertEvent.resolved_at.is_(None))
        .order_by(desc(models.AlertEvent.opened_at)).limit(100).all())
    items = [{**event_json(event), "control_id": control.id, "control_title": control.title,
              "kind": control.kind, "metric_code": rule.metric_code,
              "metric_label": ALERT_METRICS.get(control.kind, {}).get(rule.metric_code, rule.metric_code),
              "operator": rule.operator, "threshold": rule.threshold,
              "severity": rule.severity} for event, rule, control in rows]
    unacknowledged_total = (db.query(models.AlertEvent)
        .filter_by(owner_id=user.id, resolved_at=None, acknowledged_at=None).count())
    return {"items": items, "unacknowledged_total": unacknowledged_total}


# Calendarios propios, API independiente de Odoo.
app.include_router(calendar_router)
app.include_router(calendar_delivery_router)
app.include_router(calendar_integrations_router)
