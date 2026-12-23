import csv
import io
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from app import db as db_module, models
from app.db import Base, SessionLocal
from app.main import app
from app.config import settings
from app.alerts import evaluate_rules
from app.export import make_csv


@pytest.fixture
def client(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'alerts.db'}", connect_args={"check_same_thread": False})
    previous = SessionLocal.kw.get('bind')
    db_module.engine = engine
    SessionLocal.configure(bind=engine)
    Base.metadata.create_all(engine)
    monkeypatch.setattr(settings, 'signup_invite_code', 'invite')
    monkeypatch.setattr(settings, 'session_cookie_secure', False)
    monkeypatch.setattr(settings, 'allowed_odoo_hosts', 'odoo.example.com')
    monkeypatch.setattr(settings, 'encryption_key', 'H6LQMvXDJzzjmubAZhoELfw8GPIpYi-jcRByLphwE_0=')
    with TestClient(app) as cli:
        yield cli
    SessionLocal.configure(bind=previous)
    engine.dispose()


def register(client, alias):
    resp = client.post('/api/v1/auth/register', json={
        'username':alias, 'password':'x', 'display_name':'User', 'invite_code':'invite'})
    assert resp.status_code == 200, resp.text
    return {'x-csrf-token': client.cookies.get('control_csrf')}


def control(client, hdr, kind='ecommerce'):
    res = client.post('/api/v1/odoo-connections', headers=hdr, json={
        'alias':'a', 'url':'https://odoo.example.com', 'database':'db', 'login':'admin', 'password':'secret'})
    assert res.status_code == 201, res.text
    res = client.post('/api/v1/controls', headers=hdr, json={
        'title':'Prueba', 'connection_id':res.json()['id'], 'kind':kind, 'options':{}})
    assert res.status_code == 201, res.text
    return res.json()['id']


def payload(value, complete=True, kind='ecommerce'):
    return {'kind':kind, 'cards':[{'code':'web_cancelled', 'label':'Web cancelados', 'value':value,
                                   'unit':'pedidos'}], 'complete':complete, 'details':[], 'daily':[]}


def add_snapshot(cid, p):
    with SessionLocal() as db:
        ctl = db.get(models.Control, cid)
        db.add(models.Snapshot(owner_id=ctl.owner_id, control_id=cid, payload=p))
        db.commit()
        evaluate_rules(db, ctl, p)
        db.commit()


def test_lifecycle_and_csrf(client):
    hdr = register(client, 'primero')
    cid = control(client, hdr)
    no_csrf = client.post(f'/api/v1/controls/{cid}/alert-rules', json={
        'metric_code':'web_cancelled', 'operator':'gt','threshold':2})
    assert no_csrf.status_code == 403
    invalid = client.post(f'/api/v1/controls/{cid}/alert-rules', headers=hdr, json={
        'metric_code':'purchase_conflicts', 'operator':'gt', 'threshold':0})
    assert invalid.status_code == 422
    invalid_nan = client.post(f'/api/v1/controls/{cid}/alert-rules', headers=hdr, json={
        'metric_code':'web_cancelled', 'operator':'gt', 'threshold':'NaN'})
    assert invalid_nan.status_code == 422
    created = client.post(f'/api/v1/controls/{cid}/alert-rules', headers=hdr, json={
        'metric_code':'web_cancelled', 'operator':'gt', 'threshold':2, 'severity':'critical'})
    assert created.status_code == 201, created.text
    rid = created.json()['id']
    add_snapshot(cid, payload(3))
    evs = client.get(f'/api/v1/controls/{cid}/alerts').json()
    assert evs['unacknowledged_open'] == 1
    assert len(evs['events']) == 1
    eid = evs['events'][0]['id']
    add_snapshot(cid, payload(4))
    assert len(client.get(f'/api/v1/controls/{cid}/alerts').json()['events']) == 1
    ack = client.post(f'/api/v1/controls/{cid}/alerts/{eid}/acknowledge', headers=hdr)
    assert ack.status_code == 200
    assert client.get(f'/api/v1/controls/{cid}/alerts').json()['unacknowledged_open'] == 0
    add_snapshot(cid, payload(0, complete=False))
    assert client.get(f'/api/v1/controls/{cid}/alerts').json()['events'][0]['resolved_at'] is None
    add_snapshot(cid, payload(1, complete=True))
    assert client.get(f'/api/v1/controls/{cid}/alerts').json()['events'][0]['resolved_at'] is not None
    add_snapshot(cid, payload(3))
    assert len(client.get(f'/api/v1/controls/{cid}/alerts').json()['events']) == 2
    assert client.delete(f'/api/v1/controls/{cid}/alert-rules/{rid}', headers=hdr).status_code == 200
    assert client.get(f'/api/v1/controls/{cid}/alerts').json()['events'] == []


def test_owner_isolation_and_cleanup(client):
    hdr = register(client, 'a')
    cid = control(client, hdr)
    rule = client.post(f'/api/v1/controls/{cid}/alert-rules', headers=hdr, json={
        'metric_code':'web_confirmed', 'operator':'gte', 'threshold':0})
    assert rule.status_code == 201
    rid = rule.json()['id']
    register(client, 'b')
    other = {'x-csrf-token':client.cookies.get('control_csrf')}
    assert client.get(f'/api/v1/controls/{cid}/alert-rules').status_code == 404
    assert client.get(f'/api/v1/controls/{cid}/alerts').status_code == 404
    assert client.get(f'/api/v1/controls/{cid}/export').status_code == 404
    assert client.post(f'/api/v1/controls/{cid}/alert-rules', headers=other, json={
        'metric_code':'web_confirmed', 'operator':'gte', 'threshold':0}).status_code == 404
    assert client.delete(f'/api/v1/controls/{cid}/alert-rules/{rid}', headers=other).status_code == 404
    hdr = register(client, 'c')
    c2 = control(client, hdr)
    assert client.get(f'/api/v1/controls/{c2}/export').status_code == 409
    assert client.delete(f'/api/v1/controls/{c2}', headers=hdr).status_code == 200


def test_export_installations_archived_and_csv_injection(client):
    hdr = register(client, 'instalaciones')
    cid = control(client, hdr, kind='installations')
    add_snapshot(cid, {'kind':'installations', 'complete':True, 'cards':[], 'details':[
        {'project_id':1, 'name':'=1+2', 'active':True, 'stage_name':'Pendiente', 'purchase_orders':1,
         'commitments':[{'amount_untaxed':50.5,'currency_symbol':'€'}]},
        {'project_id':2, 'name':'Proyecto archivado', 'active':False, 'commitments':[]},
    ]})
    resp = client.get(f'/api/v1/controls/{cid}/export')
    assert resp.status_code == 200
    assert resp.content.startswith(b'\xef\xbb\xbf')
    lines = list(csv.reader(io.StringIO(resp.content.decode('utf-8-sig')), delimiter=';'))
    assert not any('Proyecto archivado' in line for line in lines)
    assert any("'=1+2" in line for line in lines)
    assert any('€' in line for line in lines)
    assert 'attachment' in resp.headers['content-disposition']


def test_export_ecommerce_period_required(client):
    hdr = register(client, 'ecommerce')
    cid = control(client, hdr)
    add_snapshot(cid, {'kind':'ecommerce','complete':True,'period_schema':None,'cards':[], 'details':[]})
    assert client.get(f'/api/v1/controls/{cid}/export').status_code == 409
    add_snapshot(cid, {'kind':'ecommerce','complete':True,'period_schema':1,'cards':[], 'daily':[
        {'date':'2026-10-01','channel':'web','currency_symbol':'€','total':1,'confirmed':1,
         'cancelled':0,'draft':0,'amount_untaxed':32.0}]})
    resp = client.get(f'/api/v1/controls/{cid}/export')
    assert resp.status_code == 200 and b'32.0' in resp.content


def test_provisional_conflict_count_allowed_but_other_provisional_skipped():
    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    with __import__('sqlalchemy').orm.Session(engine) as db:
        u = models.User(email='a', display_name='a', password_hash='x'); db.add(u); db.flush()
        c = models.Connection(owner_id=u.id,alias='a',url='https://odoo.example.com',database='db',login='l',password_ciphertext='x')
        db.add(c);db.flush()
        ctl = models.Control(owner_id=u.id,connection_id=c.id,kind='installations',title='i')
        db.add(ctl);db.flush()
        rule = models.AlertRule(owner_id=u.id, control_id=ctl.id, metric_code='purchase_conflicts',operator='gt',threshold=0)
        db.add(rule);db.flush()
        assert evaluate_rules(db,ctl,{'kind':'installations','complete':True,'cards':[
            {'code':'purchase_conflicts','value':1,'provisional':True}]}) == 1
        db.flush()
        assert db.query(models.AlertEvent).count() == 1


def test_global_inbox_is_private_and_only_unresolved(client):
    hdr = register(client, 'global1')
    cid = control(client, hdr)
    res = client.post(f'/api/v1/controls/{cid}/alert-rules', headers=hdr, json={
        'metric_code':'web_cancelled','operator':'gt','threshold':0})
    assert res.status_code == 201
    add_snapshot(cid, payload(3))
    inbox = client.get('/api/v1/alerts')
    assert inbox.status_code == 200
    assert inbox.json()['unacknowledged_total'] == 1
    assert inbox.json()['items'][0]['control_id'] == cid
    register(client, 'global2')
    inbox_other = client.get('/api/v1/alerts')
    assert inbox_other.status_code == 200
    assert inbox_other.json()['items'] == []
    assert inbox_other.json()['unacknowledged_total'] == 0
    login = client.post('/api/v1/auth/login', json={'username':'global1','password':'x'})
    assert login.status_code == 200
    add_snapshot(cid, payload(0))
    assert client.get('/api/v1/alerts').json()['items'] == []


def test_add_rule_evaluates_existing_snapshot(client):
    hdr = register(client, 'snapshot')
    cid = control(client, hdr)
    add_snapshot(cid, payload(3))
    res = client.post(f'/api/v1/controls/{cid}/alert-rules', headers=hdr, json={
        'metric_code':'web_cancelled','operator':'gt','threshold':2})
    assert res.status_code == 201
    assert client.get(f'/api/v1/controls/{cid}/alerts').json()['unacknowledged_open'] == 1


def test_worker_process_job_opens_alert(client, monkeypatch):
    from app import worker
    hdr = register(client, 'trabajador')
    cid = control(client, hdr)
    rule = client.post(f'/api/v1/controls/{cid}/alert-rules', headers=hdr, json={
        'metric_code':'web_cancelled','operator':'gt','threshold':0})
    assert rule.status_code == 201
    job_res = client.post(f'/api/v1/controls/{cid}/sync', headers=hdr)
    assert job_res.status_code == 202
    job_id = job_res.json()['job_id']
    class FakeReader:
        def __init__(self, *args): pass
        def authenticate(self): return self
    monkeypatch.setattr(worker, 'OdooReader', FakeReader)
    monkeypatch.setattr(worker, 'extract', lambda *args: payload(2))
    with SessionLocal() as db:
        job = db.get(models.SyncJob, job_id)
        job.state = 'running'
        db.commit()
    worker.process_job(job_id)
    with SessionLocal() as db:
        assert db.get(models.SyncJob, job_id).state == 'done'
        assert db.query(models.Snapshot).filter_by(control_id=cid).count() == 1
        assert db.query(models.AlertEvent).filter_by(control_id=cid, resolved_at=None).count() == 1
