"""Independent calendar API: isolation, sharing, conflicts, recurrence and CSRF."""
from datetime import datetime, timedelta, timezone
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from app import db as db_module
from app.db import Base, SessionLocal
from app.main import app
from app.config import settings


@pytest.fixture
def client(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'calendars.db'}", connect_args={"check_same_thread": False})
    previous = SessionLocal.kw.get('bind')
    db_module.engine = engine
    SessionLocal.configure(bind=engine)
    Base.metadata.create_all(engine)
    monkeypatch.setattr(settings, "session_cookie_secure", False)
    monkeypatch.setattr(settings, "signup_invite_code", "invitacion")
    monkeypatch.setattr(settings, "encryption_key", "H6LQMvXDJzzjmubAZhoELfw8GPIpYi-jcRByLphwE_0=")
    monkeypatch.setattr(settings, "allowed_odoo_hosts", "odoo.example.com")
    with TestClient(app) as http:
        yield http
    SessionLocal.configure(bind=previous)
    engine.dispose()


def register(client, name):
    r = client.post('/api/v1/auth/register', json={
        'username': name, 'password': 'TestPass123!', 'display_name': name, 'invite_code': 'invitacion'})
    assert r.status_code == 200, r.text
    return {'x-csrf-token': client.cookies.get('control_csrf')}


def login(client, name):
    r=client.post('/api/v1/auth/login', json={'username':name,'password':'TestPass123!'})
    assert r.status_code == 200
    return {'x-csrf-token':client.cookies.get('control_csrf')}


def create_calendar(client, headers):
    ws=client.post('/api/v1/workspaces',json={'name':'OPTIMA'},headers=headers)
    assert ws.status_code == 201, ws.text
    wid=ws.json()['id']
    c=client.get(f'/api/v1/workspaces/{wid}/calendars').json()[0]
    return wid, c['id']


def event(title='Reunión',start='2026-12-01T09:00:00+01:00',end='2026-12-01T10:00:00+01:00',**kwargs):
    return {'title':title,'start_at':start,'end_at':end,**kwargs}


def test_workspace_calendar_events_and_audit(client):
    h=register(client,'owner')
    wid,cid=create_calendar(client,h)
    assert client.get('/api/v1/workspaces').json()[0]['role']=='owner'
    assert client.get(f'/api/v1/calendars/{cid}').json()['url']==f'/calendarios/{cid}'
    assert client.post(f'/api/v1/calendars/{cid}/events',json=event()).status_code==403
    res=client.post(f'/api/v1/calendars/{cid}/events',json=event(),headers=h)
    assert res.status_code==201,res.text
    eid=res.json()['id']
    params={'start':'2026-12-01T00:00:00+01:00','end':'2026-12-02T00:00:00+01:00'}
    assert len(client.get(f'/api/v1/calendars/{cid}/events',params=params).json())==1
    assert client.get(f'/api/v1/calendars/{cid}/availability',params=params).json()['available'] is False
    assert client.post(f'/api/v1/calendars/{cid}/events',headers=h,json=event(start='2026-12-01T09:30:00+01:00',end='2026-12-01T10:30:00+01:00')).status_code==409
    changed=client.patch(f'/api/v1/calendars/{cid}/events/{eid}',headers=h,json={'title':'Reunión editada'})
    assert changed.status_code==200,changed.text
    assert changed.json()['title']=='Reunión editada'
    assert client.delete(f'/api/v1/calendars/{cid}/events/{eid}',headers=h).status_code==200
    assert client.get(f'/api/v1/calendars/{cid}/availability',params=params).json()['available'] is True
    logs=client.get(f'/api/v1/calendars/{cid}/audit').json()
    assert [x['action'] for x in logs]==['deleted','updated','created']


def test_reminder_does_not_block_and_cancelled_frees_slot(client):
    h=register(client,'owner')
    _,cid=create_calendar(client,h)
    reminder=client.post(f'/api/v1/calendars/{cid}/events',headers=h,json=event(kind='reminder',blocks_availability=False))
    assert reminder.status_code==201,reminder.text
    appointment=client.post(f'/api/v1/calendars/{cid}/events',headers=h,json=event())
    assert appointment.status_code==201
    assert client.patch(f'/api/v1/calendars/{cid}/events/{appointment.json()["id"]}',headers=h,json={'status':'cancelled'}).status_code==200
    assert client.post(f'/api/v1/calendars/{cid}/events',headers=h,json=event()).status_code==201


def test_idempotency_date_validation_and_recurrence(client):
    h=register(client,'owner')
    _,cid=create_calendar(client,h)
    path=f'/api/v1/calendars/{cid}/events'
    payload=event(request_key='unique-call-123456',repeat='weekly',until='2026-12-22T23:59:00+01:00')
    first=client.post(path,headers=h,json=payload)
    assert first.status_code==201,first.text
    assert first.json()['occurrences_created']==4
    assert client.post(path,headers=h,json=payload).json()['id']==first.json()['id']
    assert client.post(path,headers=h,json=event(start='2026-12-01T09:00:00',end='2026-12-01T10:00:00')).status_code==422
    assert client.post(path,headers=h,json=event(start='2026-12-01T10:00:00+01:00',end='2026-12-01T09:00:00+01:00')).status_code==422
    assert client.post(path,headers=h,json=event(repeat='daily',until='2028-01-01T00:00:00+01:00')).status_code==422
    assert client.get(f'/api/v1/calendars/{cid}/events',params={'start':'2026-12-01T00:00:00+01:00','end':'2026-12-31T23:59:00+01:00'}).json().__len__()==4


def test_member_roles_and_user_isolation(client):
    owner=register(client,'owner')
    wid,cid=create_calendar(client,owner)
    other=register(client,'other')
    assert client.get('/api/v1/workspaces').json()==[]
    assert client.get(f'/api/v1/calendars/{cid}').status_code==404
    assert client.post(f'/api/v1/calendars/{cid}/events',headers=other,json=event()).status_code==404
    owner=login(client,'owner')
    member=client.post(f'/api/v1/workspaces/{wid}/members',headers=owner,json={'username':'other','role':'viewer'})
    assert member.status_code==201,member.text
    other=login(client,'other')
    assert client.get('/api/v1/workspaces').json()[0]['role']=='viewer'
    assert client.get(f'/api/v1/calendars/{cid}').status_code==200
    assert client.post(f'/api/v1/calendars/{cid}/events',headers=other,json=event()).status_code==403
    assert client.post(f'/api/v1/workspaces/{wid}/calendars',headers=other,json={'name':'Comercial'}).status_code==403
    owner=login(client,'owner')
    assert client.post(f'/api/v1/workspaces/{wid}/members',headers=owner,json={'username':'other','role':'editor'}).status_code==201
    other=login(client,'other')
    assert client.post(f'/api/v1/calendars/{cid}/events',headers=other,json=event()).status_code==201
    assert client.post(f'/api/v1/workspaces/{wid}/members',headers=other,json={'username':'owner','role':'editor'}).status_code==403
    owner=login(client,'owner')
    uid=[m['id'] for m in client.get(f'/api/v1/workspaces/{wid}/members').json() if m['username']=='other'][0]
    assert client.delete(f'/api/v1/workspaces/{wid}/members/{uid}',headers=owner).status_code==200
    login(client,'other')
    assert client.get(f'/api/v1/calendars/{cid}').status_code==404


def test_date_limit_timezone_and_calendar_scope(client):
    h=register(client,'owner')
    wid,cid=create_calendar(client,h)
    assert client.post(f'/api/v1/workspaces/{wid}/calendars',headers=h,json={'name':'Extra','timezone':'Not/A/Zone'}).status_code==422
    cc=client.post(f'/api/v1/workspaces/{wid}/calendars',headers=h,json={'name':'Extra','timezone':'Europe/Madrid'})
    assert cc.status_code==201,cc.text
    second=cc.json()['id']
    created=client.post(f'/api/v1/calendars/{cid}/events',headers=h,json=event())
    assert created.status_code==201
    assert client.get(f'/api/v1/calendars/{second}/events/{created.json()["id"]}').status_code==404
    assert client.patch(f'/api/v1/calendars/{second}/events/{created.json()["id"]}',headers=h,json={'title':'Oops'}).status_code==404
    assert client.get(f'/api/v1/calendars/{cid}/events',params={'start':'2026-12-01T00:00:00+01:00','end':'2027-05-01T00:00:00+02:00'}).status_code==422
    assert client.get(f'/api/v1/calendars/{cid}/events',params={'start':'2026-12-01T00:00:00','end':'2026-12-02T00:00:00'}).status_code==422


def test_optional_odoo_link_does_not_control_calendar_lifecycle(client):
    h=register(client,'owner')
    wid,cid=create_calendar(client,h)
    connection=client.post('/api/v1/odoo-connections',headers=h,json={
        'alias':'ERP secundario','url':'https://odoo.example.com','database':'test',
        'login':'reader','password':'secret'})
    assert connection.status_code == 201, connection.text
    oid=connection.json()['id']
    linked=client.post(f'/api/v1/workspaces/{wid}/odoo-connections/{oid}',headers=h)
    assert linked.status_code==201,linked.text
    assert client.get(f'/api/v1/workspaces/{wid}/odoo-connections').json()[0]['id']==oid
    assert client.delete(f'/api/v1/workspaces/{wid}/odoo-connections/{oid}',headers=h).status_code==200
    assert client.get(f'/api/v1/workspaces/{wid}/odoo-connections').json()==[]
    assert client.get(f'/api/v1/calendars/{cid}').status_code==200


def test_in_app_reminders_preserve_auth_and_ownership(client):
    from datetime import datetime, timedelta, timezone
    h=register(client,'owner')
    wid,cid=create_calendar(client,h)
    now=datetime.now(timezone.utc)
    r=client.post(f'/api/v1/calendars/{cid}/events',headers=h,json={
        'title':'Recordatorio próximo','kind':'reminder','blocks_availability':False,
        'start_at':(now+timedelta(hours=1)).isoformat(),
        'end_at':(now+timedelta(hours=2)).isoformat(),
    })
    assert r.status_code==201,r.text
    reminders=client.get('/api/v1/calendar-reminders').json()
    assert [x['title'] for x in reminders['items']]==['Recordatorio próximo']
    register(client,'other')
    assert client.get('/api/v1/calendar-reminders').json()['items']==[]
    owner=login(client,'owner')
    assert client.post(f'/api/v1/workspaces/{wid}/members',headers=owner,json={'username':'other','role':'viewer'}).status_code==201
    login(client,'other')
    assert client.get('/api/v1/calendar-reminders').json()['items'][0]['title']=='Recordatorio próximo'


def test_resource_hours_cross_calendar_and_scope(client):
    h = register(client, 'manager')
    wid, cid = create_calendar(client, h)
    second = client.post(f'/api/v1/workspaces/{wid}/calendars', headers=h, json={'name':'Visitas'}).json()['id']
    resource = client.post(f'/api/v1/workspaces/{wid}/resources',headers=h,json={
        'name':'Técnico 1','timezone':'Europe/Madrid',
        'weekly_hours':{'1':['09:00','18:00']}})
    assert resource.status_code == 201,resource.text
    rid = resource.json()['id']
    first = client.post(f'/api/v1/calendars/{cid}/events',headers=h,json=event(resource_id=rid))
    assert first.status_code == 201,first.text
    assert first.json()['resource_id']==rid
    assert client.post(f'/api/v1/calendars/{second}/events',headers=h,json=event(
        title='Conflicto',resource_id=rid)).status_code==409
    assert client.post(f'/api/v1/calendars/{second}/events',headers=h,json=event(
        title='Fuera de jornada',start='2026-12-01T18:00:00+01:00',
        end='2026-12-01T19:00:00+01:00',resource_id=rid)).status_code==409
    assert client.post(f'/api/v1/calendars/{second}/events',headers=h,json=event(
        title='Libre',start='2026-12-01T11:00:00+01:00',
        end='2026-12-01T12:00:00+01:00',resource_id=rid)).status_code==201
    r = client.get(f'/api/v1/workspaces/{wid}/resources/{rid}/availability',params={
        'start':'2026-12-01T09:30:00+01:00','end':'2026-12-01T10:30:00+01:00'})
    assert r.status_code==200 and not r.json()['available']
    query={'start':'2026-12-01T00:00:00+01:00','end':'2026-12-02T00:00:00+01:00'}
    assert client.get(f'/api/v1/calendars/{cid}/events',params=query).json()[0]['resource_id']==rid
    # Unassigned appointments need not fit resource working hours.
    assert client.post(f'/api/v1/calendars/{cid}/events',headers=h,json=event(
        title='Nota',start='2026-12-01T20:00:00+01:00',
        end='2026-12-01T21:00:00+01:00')).status_code==201


def test_recurrence_batch_edit_and_delete(client):
    h=register(client,'batchowner')
    _,cid=create_calendar(client,h)
    created=client.post(f'/api/v1/calendars/{cid}/events',headers=h,json=event(
        repeat='weekly',until='2026-12-22T23:59:00+01:00'))
    assert created.status_code==201
    eid=created.json()['id']
    changed=client.patch(f'/api/v1/calendars/{cid}/events/{eid}?scope=all',headers=h,json={'title':'Seguimiento'})
    assert changed.status_code==200,changed.text
    assert changed.json()['occurrences_updated']==4
    dates={'start':'2026-12-01T00:00:00+01:00','end':'2026-12-30T00:00:00+01:00'}
    rows=client.get(f'/api/v1/calendars/{cid}/events',params=dates).json()
    assert all(x['title']=='Seguimiento' for x in rows)
    result=client.delete(f'/api/v1/calendars/{cid}/events/{rows[1]["id"]}?scope=following',headers=h)
    assert result.status_code==200 and result.json()['occurrences_deleted']==3
    assert len(client.get(f'/api/v1/calendars/{cid}/events',params=dates).json())==1


def test_resource_isolation_permissions(client):
    owner=register(client,'companyowner')
    wid,cid=create_calendar(client,owner)
    rid=client.post(f'/api/v1/workspaces/{wid}/resources',headers=owner,json={'name':'Sala 1'}).json()['id']
    another=register(client,'stranger')
    assert client.get(f'/api/v1/workspaces/{wid}/resources').status_code==404
    assert client.post(f'/api/v1/calendars/{cid}/events',headers=another,json=event(resource_id=rid)).status_code==404
    owner=login(client,'companyowner')
    assert client.post(f'/api/v1/workspaces/{wid}/members',headers=owner,json={'username':'stranger','role':'viewer'}).status_code==201
    another=login(client,'stranger')
    assert len(client.get(f'/api/v1/workspaces/{wid}/resources').json())==1
    assert client.post(f'/api/v1/workspaces/{wid}/resources',headers=another,json={'name':'Otro'}).status_code==403
    assert client.patch(f'/api/v1/workspaces/{wid}/resources/{rid}',headers=another,json={'name':'Otro'}).status_code==403
