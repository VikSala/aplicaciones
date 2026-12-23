"""Fase 4: privacy, delivery lifecycle, timezone, idempotency and API isolation."""
from datetime import datetime, timezone, timedelta
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from app import db as db_module, models
from app.db import Base, SessionLocal
from app.main import app
from app.config import settings
from app.alerts import evaluate_rules
from app.notifications import (enqueue_due_digests, claim_delivery, process_delivery,
                               email_address, mail_ready)


@pytest.fixture
def client(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'mail.db'}", connect_args={"check_same_thread":False})
    previous = SessionLocal.kw.get('bind')
    db_module.engine = engine
    SessionLocal.configure(bind=engine)
    Base.metadata.create_all(engine)
    monkeypatch.setattr(settings, "session_cookie_secure", False)
    monkeypatch.setattr(settings, "signup_invite_code", "invite")
    monkeypatch.setattr(settings, "encryption_key", "H6LQMvXDJzzjmubAZhoELfw8GPIpYi-jcRByLphwE_0=")
    monkeypatch.setattr(settings, "allowed_odoo_hosts", "odoo.example.com")
    monkeypatch.setattr(settings, "smtp_host", "smtp.example.com")
    monkeypatch.setattr(settings, "smtp_from", "notificaciones@empresa.es")
    monkeypatch.setattr(settings, "smtp_port", 587)
    monkeypatch.setattr(settings, "smtp_starttls", True)
    monkeypatch.setattr(settings, "smtp_ssl", False)
    with TestClient(app) as c:
        yield c
    SessionLocal.configure(bind=previous)
    engine.dispose()


def register(c, username):
    r = c.post('/api/v1/auth/register', json={
        'username':username,'password':'123','display_name':username,'invite_code':'invite'})
    assert r.status_code == 200, r.text
    return r.json()['id'], {'x-csrf-token':c.cookies.get('control_csrf')}


def setup_control(c, headers):
    r = c.post('/api/v1/odoo-connections',headers=headers,json={
        'alias':'a', 'url':'https://odoo.example.com','database':'db',
        'login':'usr', 'password':'secret'})
    assert r.status_code == 201
    r = c.post('/api/v1/controls',headers=headers,json={
        'connection_id':r.json()['id'], 'title':'Mi control', 'kind':'ecommerce', 'options':{}})
    assert r.status_code == 201
    return r.json()['id']


def prefs(c, headers, **changes):
    data = {'recipient_email':'persona@empresa.es','alerts_enabled':True,
            'minimum_severity':'warning','digest_frequency':'none','digest_hour':8}
    data.update(changes)
    return c.put('/api/v1/notification-preferences',headers=headers,json=data)


def trigger_alert(cid, severity='warning', val=3, complete=True):
    with SessionLocal() as db:
        ctl = db.get(models.Control,cid)
        rule = db.query(models.AlertRule).filter_by(control_id=cid).first()
        if rule is None:
            rule = models.AlertRule(owner_id=ctl.owner_id,control_id=cid,
                                    metric_code='web_cancelled',operator='gt',threshold=1,severity=severity)
            db.add(rule); db.flush()
        payload={'kind':'ecommerce','complete':complete,
                 'cards':[{'code':'web_cancelled','label':'Web cancelados','value':val,'unit':'pedidos'}]}
        evaluate_rules(db, ctl, payload)
        db.commit()


def test_opt_in_defaults_validation_csrf_and_isolation(client):
    a, auth = register(client,'user-a')
    assert client.get('/api/v1/notification-preferences').json() == {
        'recipient_email':'', 'alerts_enabled':False,'minimum_severity':'warning',
        'digest_frequency':'none','digest_hour':8,'smtp_configured':True}
    assert client.put('/api/v1/notification-preferences',json={
        'recipient_email':'x@empresa.es','alerts_enabled':True}).status_code == 403
    assert prefs(client,auth,recipient_email=None).status_code == 422
    assert prefs(client,auth,recipient_email='not-an-email').status_code == 422
    assert prefs(client,auth,recipient_email='a\nB@empresa.es').status_code == 422
    assert prefs(client,auth,digest_hour=24).status_code == 422
    assert prefs(client,auth).status_code == 200
    assert client.get('/api/v1/notification-preferences').json()['recipient_email'] == 'persona@empresa.es'
    b, other = register(client,'user-b')
    assert client.get('/api/v1/notification-preferences').json()['alerts_enabled'] is False
    assert client.get('/api/v1/notification-deliveries').json() == []
    assert b != a
    assert client.post('/api/v1/notification-test',headers=other).status_code == 409


def test_alert_queued_once_and_dismissed_on_resolution(client,monkeypatch):
    a,auth=register(client,'user-alert')
    cid=setup_control(client,auth)
    assert prefs(client,auth).status_code == 200
    trigger_alert(cid,val=3)
    trigger_alert(cid,val=4)
    with SessionLocal() as db:
        rows=db.query(models.NotificationDelivery).filter_by(owner_id=a).all()
        assert len(rows)==1 and rows[0].kind=='alert'
        assert 'Mi control' in rows[0].body
        assert 'cliente' not in rows[0].body
        assert claim_delivery(db)
    # Resolved while queued; no stale alert mail will be sent.
    trigger_alert(cid,val=0)
    def should_not_send(*args,**kwargs):
        raise AssertionError('Should skip stale alert')
    monkeypatch.setattr('app.notifications._send_email',should_not_send)
    with SessionLocal() as db:
        assert not process_delivery(db, rows[0].id)
        assert db.get(models.NotificationDelivery,rows[0].id).state=='skipped'


def test_warning_threshold_and_owner_override(client):
    _,auth=register(client,'user-critical')
    cid=setup_control(client,auth)
    prefs(client,auth,minimum_severity='critical')
    trigger_alert(cid,severity='warning')
    with SessionLocal() as db:
        assert db.query(models.NotificationDelivery).count()==0


def test_sending_mail_retry_and_history(client,monkeypatch):
    _,auth=register(client,'user-test')
    prefs(client,auth,alerts_enabled=False)
    res=client.post('/api/v1/notification-test',headers=auth)
    assert res.status_code==202
    delivery_id=res.json()['delivery_id']
    # At most three test messages per hour; isolated from clients.
    assert client.post('/api/v1/notification-test',headers=auth).status_code==202
    assert client.post('/api/v1/notification-test',headers=auth).status_code==202
    assert client.post('/api/v1/notification-test',headers=auth).status_code==429
    assert len(client.get('/api/v1/notification-deliveries').json())==3
    with SessionLocal() as db:
        assert claim_delivery(db) == delivery_id
    def fail_mail(msg):
        raise ConnectionError('DO NOT EXPOSE SMTP PASSWORD')
    monkeypatch.setattr('app.notifications._send_email',fail_mail)
    with SessionLocal() as db:
        assert not process_delivery(db,delivery_id)
        item=db.get(models.NotificationDelivery,delivery_id)
        assert item.state=='pending' and item.attempts==1
        assert item.last_error_code=='ConnectionError'
        assert 'PASSWORD' not in item.last_error_code
    # Next retry can deliver once when the server is reachable.
    monkeypatch.setattr('app.notifications._send_email',lambda d:None)
    with SessionLocal() as db:
        item=db.get(models.NotificationDelivery,delivery_id)
        item.next_attempt_at=models.now()-timedelta(seconds=1)
        db.commit()
        assert claim_delivery(db) == delivery_id
        assert process_delivery(db,delivery_id) is True
        assert db.get(models.NotificationDelivery,delivery_id).state=='sent'


def test_change_recipient_prevents_pending_delivery(client,monkeypatch):
    _,auth=register(client,'changed')
    prefs(client,auth,alerts_enabled=False)
    res=client.post('/api/v1/notification-test',headers=auth)
    did=res.json()['delivery_id']
    assert prefs(client,auth,recipient_email='otro@empresa.es',alerts_enabled=False).status_code==200
    monkeypatch.setattr('app.notifications._send_email',lambda d:(_ for _ in ()).throw(AssertionError('mail sent')))
    with SessionLocal() as db:
        assert claim_delivery(db)==did
        assert not process_delivery(db,did)
        assert db.get(models.NotificationDelivery,did).state=='skipped'


def test_digest_timezone_dst_idempotency_and_no_snapshots(client):
    user,auth=register(client,'digest')
    cid=setup_control(client,auth)
    prefs(client,auth,alerts_enabled=False,digest_frequency='daily',digest_hour=8)
    # 06:30 UTC is 08:30 Madrid in summer; 06:30 UTC is 07:30 in winter.
    with SessionLocal() as db:
        summer=datetime(2026,7,10,6,30,tzinfo=timezone.utc)
        assert enqueue_due_digests(db,summer)==1
        db.commit()
        assert enqueue_due_digests(db,summer)==0
        winter=datetime(2026,12,10,6,30,tzinfo=timezone.utc)
        assert enqueue_due_digests(db,winter)==0
        assert enqueue_due_digests(db,datetime(2026,12,10,7,30,tzinfo=timezone.utc))==1
        db.commit()
        assert db.query(models.NotificationDelivery).filter_by(owner_id=user,kind='digest').count()==2
    prefs(client,auth,alerts_enabled=False,digest_frequency='weekly',digest_hour=8)
    with SessionLocal() as db:
        # 2026-10-19 is Monday. Madrid offset +2.
        assert enqueue_due_digests(db,datetime(2026,10,19,6,5,tzinfo=timezone.utc))==1
        db.commit()
        assert enqueue_due_digests(db,datetime(2026,10,19,6,10,tzinfo=timezone.utc))==0
        assert enqueue_due_digests(db,datetime(2026,10,20,7,0,tzinfo=timezone.utc))==0


def test_disabled_smtp_does_not_send(client,monkeypatch):
    _,auth=register(client,'no-smtp')
    monkeypatch.setattr(settings,'smtp_host','')
    assert mail_ready() is False
    assert prefs(client,auth,alerts_enabled=False).status_code==200
    assert client.get('/api/v1/notification-preferences').json()['smtp_configured'] is False
    assert client.post('/api/v1/notification-test',headers=auth).status_code==409


def test_mail_address_api_rejects_bad_input():
    assert email_address(' PERSONA@empresa.es ') == 'PERSONA@empresa.es'
    with pytest.raises(ValueError):
        email_address('not valid')


def test_worker_sync_creates_mail_without_external_sending(client, monkeypatch):
    """End to end to the durable outbox: work sync + alert + preference."""
    from app import worker
    _, auth = register(client, 'worker-integrated')
    cid = setup_control(client, auth)
    prefs(client, auth)
    r = client.post(f'/api/v1/controls/{cid}/alert-rules',headers=auth,json={
        'metric_code':'web_cancelled','operator':'gt','threshold':0})
    assert r.status_code == 201
    job = client.post(f'/api/v1/controls/{cid}/sync',headers=auth)
    assert job.status_code == 202
    jid = job.json()['job_id']
    class FakeReader:
        def __init__(self,*args):pass
        def authenticate(self):return self
    monkeypatch.setattr(worker,'OdooReader',FakeReader)
    monkeypatch.setattr(worker,'extract',lambda *args: {
        'kind':'ecommerce','complete':True,'cards':[
            {'code':'web_cancelled','label':'Web cancelados','unit':'pedidos','value':1}]})
    with SessionLocal() as db:
        j=db.get(models.SyncJob,jid);j.state='running';db.commit()
    worker.process_job(jid)
    with SessionLocal() as db:
        deliveries=db.query(models.NotificationDelivery).all()
        assert len(deliveries)==1
        assert deliveries[0].state=='pending'
        assert db.get(models.SyncJob,jid).state=='done'
        assert db.query(models.Snapshot).count()==1


def test_smtp_transport_always_encrypted(client,monkeypatch):
    from app import notifications
    _, auth = register(client, 'transport')
    prefs(client,auth,alerts_enabled=False)
    did=client.post('/api/v1/notification-test',headers=auth).json()['delivery_id']
    events=[]
    class FakeSMTP:
        def __init__(self, host,port,timeout): events.append(('open',host,port))
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def starttls(self): events.append(('tls',))
        def login(self,user,pwd):events.append(('login',user))
        def send_message(self,msg):events.append(('send',msg['To'],msg['Subject']))
    monkeypatch.setattr(notifications,'SMTP',FakeSMTP)
    monkeypatch.setattr(settings,'smtp_username','emailer')
    monkeypatch.setattr(settings,'smtp_password','a-test-password')
    with SessionLocal() as db:
        assert claim_delivery(db)==did
        assert process_delivery(db,did)
        assert db.get(models.NotificationDelivery,did).state=='sent'
    assert [e[0] for e in events]==['open','tls','login','send']
    assert events[3][1]=='persona@empresa.es'
    assert all('a-test-password' not in str(e) for e in events)
