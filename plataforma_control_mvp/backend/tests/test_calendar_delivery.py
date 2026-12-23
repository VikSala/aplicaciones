"""Calendar reminder/push behavior, opt-in, permissions, cancellation and idempotency."""
import base64
import sys
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from app import db as db_module, models
from app.db import Base, SessionLocal
from app.main import app
from app.config import settings
from app import calendar_delivery as delivery


def encode(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b'=').decode()


@pytest.fixture
def env(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path/'mobile.db'}", connect_args={'check_same_thread': False})
    previous = SessionLocal.kw.get('bind')
    db_module.engine = engine
    SessionLocal.configure(bind=engine)
    Base.metadata.create_all(bind=engine)
    monkeypatch.setattr(settings, 'signup_invite_code', 'join')
    monkeypatch.setattr(settings, 'session_cookie_secure', False)
    monkeypatch.setattr(settings, 'encryption_key', 'H6LQMvXDJzzjmubAZhoELfw8GPIpYi-jcRByLphwE_0=')
    monkeypatch.setattr(settings, 'web_push_vapid_public_key', encode(b'\x04'+b'\x01'*64))
    monkeypatch.setattr(settings, 'web_push_vapid_private_key', encode(b'pretend-private-key'))
    monkeypatch.setattr(settings, 'web_push_vapid_subject', 'mailto:admin@example.com')
    with TestClient(app) as client:
        yield client
    SessionLocal.configure(bind=previous)
    engine.dispose()


def register(c, username):
    r = c.post('/api/v1/auth/register', json={'username':username,'display_name':username,
        'password':'TestPassword123!','invite_code':'join'})
    assert r.status_code == 200, r.text
    return {'x-csrf-token': c.cookies['control_csrf']}


def login(c, username):
    r = c.post('/api/v1/auth/login', json={'username':username,'password':'TestPassword123!'})
    assert r.status_code == 200, r.text
    return {'x-csrf-token':c.cookies['control_csrf']}


def make_event(c, h, minutes=1):
    w = c.post('/api/v1/workspaces', headers=h, json={'name':'Negocio'})
    assert w.status_code == 201, w.text
    workspace_id = w.json()['id']
    cid = c.get(f'/api/v1/workspaces/{workspace_id}/calendars').json()[0]['id']
    start = datetime.now(timezone.utc) + timedelta(minutes=minutes)
    r = c.post(f'/api/v1/calendars/{cid}/events',headers=h,json={
        'title':'Cliente reservado', 'start_at':start.isoformat(),
        'end_at':(start+timedelta(minutes=30)).isoformat(),
        'reminder_minutes':minutes})
    assert r.status_code == 201, r.text
    return workspace_id,cid,r.json()['id']


def subscription():
    return {'endpoint':'https://fcm.googleapis.com/fcm/send/device-test-01234567890123456789',
            'keys':{'p256dh':encode(b'\x04'+b'\x01'*64),'auth':encode(b'\x10'*16)}}


def test_disabled_by_default_and_requires_csrf(env):
    c=env
    assert c.get('/api/v1/calendar-notification-preferences').status_code==401
    h=register(c,'user1')
    p=c.get('/api/v1/calendar-notification-preferences').json()
    assert p['email_enabled'] is False and p['push_enabled'] is False
    assert c.put('/api/v1/calendar-notification-preferences',json={'push_enabled':True}).status_code==403
    assert c.put('/api/v1/calendar-notification-preferences',headers=h,json={'email_enabled':True,'recipient_email':'bad'}).status_code==422
    assert c.put('/api/v1/calendar-notification-preferences',headers=h,json={'push_enabled':True}).status_code==200


def test_push_host_restriction_device_isolation_and_encryption(env):
    c=env
    h1=register(c,'owner')
    payload=subscription()
    for bad in ['http://fcm.googleapis.com/a', 'https://localhost/private',
                'https://127.0.0.1/private','https://evil.example.net/a', 'https://fcm.googleapis.com:8443/a']:
        assert c.post('/api/v1/calendar-push-subscriptions',headers=h1,json={**payload,'endpoint':bad}).status_code==422
    res=c.post('/api/v1/calendar-push-subscriptions',headers=h1,json=payload)
    assert res.status_code==201, res.text
    assert res.json()['registered_devices']==1
    with SessionLocal() as db:
        sub=db.query(models.CalendarPushSubscription).first()
        assert payload['endpoint'] not in sub.endpoint_ciphertext
        assert payload['keys']['auth'] not in sub.auth_ciphertext
    h2=register(c,'other')
    assert c.post('/api/v1/calendar-push-subscriptions',headers=h2,json=payload).status_code==409
    assert c.request('DELETE','/api/v1/calendar-push-subscriptions',headers=h2,json={'endpoint':payload['endpoint']}).status_code==200
    assert c.get('/api/v1/calendar-notification-preferences').json()['registered_devices']==0
    h1=login(c,'owner')
    assert c.get('/api/v1/calendar-notification-preferences').json()['registered_devices']==1
    assert c.request('DELETE','/api/v1/calendar-push-subscriptions',headers=h1,json={'endpoint':payload['endpoint']}).status_code==200
    assert c.get('/api/v1/calendar-notification-preferences').json()['registered_devices']==0


def test_mail_queue_and_exactly_one_delivery_when_repeated(env, monkeypatch):
    c=env
    h=register(c,'u1')
    _,cid,eid=make_event(c,h)
    monkeypatch.setattr(delivery, 'mail_ready', lambda:True)
    sent=[]
    monkeypatch.setattr(delivery,'_send_email',lambda payload: sent.append((payload.recipient_email,payload.subject,payload.body)))
    r=c.put('/api/v1/calendar-notification-preferences',headers=h,json={
        'email_enabled':True,'recipient_email':'user@example.com'})
    assert r.status_code==200,r.text
    with SessionLocal() as db:
        current=models.now()+timedelta(seconds=10)
        assert delivery.enqueue_calendar_reminders(db,current)==1
        db.commit()
        assert delivery.enqueue_calendar_reminders(db,current)==0
        db.commit()
        rid=delivery.claim_reminder(db)
        assert rid
        assert delivery.process_reminder(db,rid) is True
        assert delivery.claim_reminder(db) is None
        assert len(sent)==1 and 'Cliente reservado' in sent[0][2]
        assert db.get(models.CalendarReminderDelivery,rid).state == 'sent'


def test_no_message_after_cancellation_or_membership_revocation(env,monkeypatch):
    c=env
    owner=register(c,'owner')
    wid,cid,eid=make_event(c,owner)
    viewer=register(c,'viewer')
    monkeypatch.setattr(delivery,'mail_ready',lambda:True)
    c.put('/api/v1/calendar-notification-preferences',headers=viewer,
          json={'email_enabled':True,'recipient_email':'viewer@example.com'})
    owner=login(c,'owner')
    assert c.post(f'/api/v1/workspaces/{wid}/members',headers=owner,
                  json={'username':'viewer','role':'viewer'}).status_code==201
    with SessionLocal() as db:
        assert delivery.enqueue_calendar_reminders(db,models.now()+timedelta(seconds=10))==1
        db.commit()
        rid=delivery.claim_reminder(db)
    # Remove access before sending: worker must re-check access.
    with SessionLocal() as db:
        member=db.query(models.CalendarMembership).first()
        db.delete(member)
        db.commit()
        assert delivery.process_reminder(db,rid) is False
        assert db.get(models.CalendarReminderDelivery,rid).state == 'skipped'


def test_edit_invalidates_queued_reminder(env, monkeypatch):
    c=env
    h=register(c,'owner')
    _,cid,eid=make_event(c,h)
    monkeypatch.setattr(delivery,'mail_ready',lambda:True)
    c.put('/api/v1/calendar-notification-preferences',headers=h,
          json={'email_enabled':True,'recipient_email':'owner@example.com'})
    with SessionLocal() as db:
        assert delivery.enqueue_calendar_reminders(db,models.now()+timedelta(seconds=10))==1
        db.commit()
        rid=delivery.claim_reminder(db)
    assert c.patch(f'/api/v1/calendars/{cid}/events/{eid}',headers=h,json={'status':'cancelled'}).status_code==200
    with SessionLocal() as db:
        assert delivery.process_reminder(db,rid) is False
        assert db.get(models.CalendarReminderDelivery,rid).state=='skipped'


def test_push_payload_is_generic_and_uses_authenticated_calendar_link(env, monkeypatch):
    c=env
    h=register(c,'owner')
    _,cid,eid=make_event(c,h)
    assert c.post('/api/v1/calendar-push-subscriptions',headers=h,json=subscription()).status_code==201
    sent=[]
    monkeypatch.setitem(sys.modules,'pywebpush',SimpleNamespace(webpush=lambda **kwargs:sent.append(kwargs)))
    with SessionLocal() as db:
        assert delivery.enqueue_calendar_reminders(db,models.now()+timedelta(seconds=10))==1
        db.commit()
        rid=delivery.claim_reminder(db)
        assert delivery.process_reminder(db,rid) is True
    import json
    payload=json.loads(sent[0]['data'])
    assert 'Cliente reservado' not in sent[0]['data']
    assert payload['url']==f'/calendarios/{cid}'
    assert sent[0]['vapid_claims']['sub']=='mailto:admin@example.com'


def test_failed_delivery_can_retry_without_leaking_exception(env, monkeypatch):
    c=env
    h=register(c,'owner')
    make_event(c,h)
    monkeypatch.setattr(delivery,'mail_ready',lambda:True)
    c.put('/api/v1/calendar-notification-preferences',headers=h,
          json={'email_enabled':True,'recipient_email':'owner@example.com'})
    monkeypatch.setattr(delivery,'_send_email',lambda _: (_ for _ in ()).throw(RuntimeError('secret: should not be logged')))
    with SessionLocal() as db:
        delivery.enqueue_calendar_reminders(db,models.now()+timedelta(seconds=10))
        db.commit()
        rid=delivery.claim_reminder(db)
        assert delivery.process_reminder(db,rid) is False
        row=db.get(models.CalendarReminderDelivery,rid)
        assert row.state=='pending' and row.last_error_code=='RuntimeError'
        assert 'secret:' not in row.last_error_code
