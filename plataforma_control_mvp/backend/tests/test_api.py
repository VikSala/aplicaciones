import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from app import db as db_module
from app.db import Base, SessionLocal
from app.main import app
from app.config import settings


@pytest.fixture
def client(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False})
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


def register(client, email, name='Persona'):
    r = client.post('/api/v1/auth/register', json={
        'username': email, 'password': 'UnaPassMuyLarga!123', 'display_name': name, 'invite_code': 'invitacion'
    })
    assert r.status_code == 200, r.text
    return client.cookies.get('control_csrf')


def header(token):
    return {'x-csrf-token': token}


def test_cookie_csrf_and_owner_isolation(client):
    assert client.get('/api/v1/me').status_code == 401
    csrf = register(client, 'a@example.com', 'A')
    bad = client.post('/api/v1/odoo-connections', json={
        'alias': 'Odoo', 'url': 'https://odoo.example.com', 'database': 'db', 'login': 'reader', 'password': 'secret'
    })
    assert bad.status_code == 403
    response = client.post('/api/v1/odoo-connections', headers=header(csrf), json={
        'alias': 'Odoo', 'url': 'https://odoo.example.com', 'database': 'db', 'login': 'reader', 'password': 'secret'
    })
    assert response.status_code == 201, response.text
    assert 'password' not in response.text
    conn_id = response.json()['id']
    cc = client.post('/api/v1/controls', headers=header(csrf), json={
        'title': 'Ventas', 'kind': 'ecommerce', 'connection_id': conn_id, 'options': {}
    })
    assert cc.status_code == 201, cc.text
    cid = cc.json()['id']
    register(client, 'b@example.com', 'B')
    assert client.get(f'/api/v1/controls/{cid}/metrics').status_code == 404
    assert client.post(f'/api/v1/odoo-connections/{conn_id}/test', headers=header(client.cookies.get('control_csrf'))).status_code == 404
    assert client.get('/api/v1/controls').json() == []


def test_alias_login_and_short_password(client):
    csrf = client.post('/api/v1/auth/register', json={
        'username': '  Alias-DNI-123  ', 'password': 'a',
        'display_name': 'Persona 1', 'invite_code': 'invitacion'
    })
    assert csrf.status_code == 200, csrf.text
    assert csrf.json()['username'] == 'alias-dni-123'
    assert client.get('/api/v1/me').json()['username'] == 'alias-dni-123'
    login = client.post('/api/v1/auth/login', json={'username': 'ALIAS-DNI-123', 'password': 'a'})
    assert login.status_code == 200, login.text
    assert login.json()['username'] == 'alias-dni-123'


def test_empty_password_and_duplicate_alias_are_rejected(client):
    register(client, 'mipersonal')
    res = client.post('/api/v1/auth/register', json={
        'username': 'MIPERSONAL', 'password': 'x', 'display_name': 'Otra', 'invite_code': 'invitacion'
    })
    assert res.status_code == 409
    bad = client.post('/api/v1/auth/login', json={'username': 'mipersonal', 'password': ''})
    assert bad.status_code == 422


def add_source(client, csrf):
    res = client.post('/api/v1/odoo-connections', headers=header(csrf), json={
        'alias': 'Lectura', 'url': 'https://odoo.example.com', 'database': 'main',
        'login': 'reader', 'password': 'secret'})
    assert res.status_code == 201, res.text
    return res.json()['id']


def add_card(client, csrf, source, title='Control', kind='ecommerce', **kwargs):
    res = client.post('/api/v1/controls', headers=header(csrf), json={
        'connection_id': source, 'title': title, 'kind': kind, **kwargs})
    assert res.status_code == 201, res.text
    return res.json()['id']


def test_cards_edit_duplicate_order_and_isolation(client):
    csrf = register(client, 'edit-owner')
    conn = add_source(client, csrf)
    a = add_card(client, csrf, conn, 'Primera')
    b = add_card(client, csrf, conn, 'Segunda', kind='remote_work',
                 options={'employee_id': 6, 'assignee_user_id': 7, 'project_id': 11})
    c = add_card(client, csrf, conn, 'Tercera')
    ids = [r['id'] for r in client.get('/api/v1/controls').json()]
    assert ids == [a, b, c]

    copied = client.post(f'/api/v1/controls/{b}/duplicate', headers=header(csrf))
    assert copied.status_code == 201, copied.text
    clone = copied.json()
    assert clone['id'] != b and clone['title'] == 'Copia de Segunda'
    assert clone['options'] == {'employee_id': 6, 'assignee_user_id': 7, 'project_id': 11}
    assert [r['id'] for r in client.get('/api/v1/controls').json()] == [a, b, clone['id'], c]
    assert client.get(f'/api/v1/controls/{clone["id"]}/metrics').json()['metrics'] is None

    moved = client.put('/api/v1/controls/order', headers=header(csrf), json={
        'ids': [c, clone['id'], b, a]})
    assert moved.status_code == 200 and [x['position'] for x in moved.json()] == [0, 1, 2, 3]
    assert [r['id'] for r in client.get('/api/v1/controls').json()] == [c, clone['id'], b, a]
    assert client.put('/api/v1/controls/order', headers=header(csrf), json={
        'ids': [c, c, b, a]}).status_code == 400
    patch = client.patch(f'/api/v1/controls/{a}', headers=header(csrf), json={
        'title': 'Modificada', 'position': 1})
    assert patch.status_code == 200 and patch.json()['title'] == 'Modificada'
    assert [r['id'] for r in client.get('/api/v1/controls').json()] == [c, a, clone['id'], b]
    assert client.patch(f'/api/v1/controls/{a}', headers=header(csrf), json={
        'title': '  '}).status_code == 400

    csrf2 = register(client, 'other-owner')
    assert client.post(f'/api/v1/controls/{a}/duplicate', headers=header(csrf2)).status_code == 404
    assert client.patch(f'/api/v1/controls/{a}', headers=header(csrf2), json={'title': 'Hack'}).status_code == 404
    assert client.put('/api/v1/controls/order', headers=header(csrf2), json={
        'ids': [a]}).status_code == 400
    own2 = add_source(client, csrf2)
    assert own2 != conn
    assert client.post('/api/v1/controls', headers=header(csrf2), json={
        'connection_id': conn, 'title': 'Cruce', 'kind': 'ecommerce'}).status_code == 404


def test_cards_source_change_invalidates_snapshots_and_handles_alerts(client):
    from app import models
    csrf = register(client, 'source-owner')
    source_a = add_source(client, csrf)
    source_b = add_source(client, csrf)
    cid = add_card(client, csrf, source_a, 'Instalaciones', kind='installations')
    with SessionLocal() as db:
        user = db.query(models.User).filter_by(email='source-owner').one()
        db.add(models.Snapshot(owner_id=user.id, control_id=cid, payload={
            'kind': 'installations', 'cards': [], 'details': [], 'complete': True}))
        db.commit()
    assert client.get(f'/api/v1/controls/{cid}/metrics').json()['metrics'] is not None
    # A name-only update leaves the latest snapshot intact.
    assert client.patch(f'/api/v1/controls/{cid}', headers=header(csrf), json={
        'title': 'Otro título'}).status_code == 200
    assert client.get(f'/api/v1/controls/{cid}/metrics').json()['metrics'] is not None
    wrong = client.patch(f'/api/v1/controls/{cid}', headers=header(csrf), json={
        'options': {'unexpected': 3}})
    assert wrong.status_code == 400
    assert client.get(f'/api/v1/controls/{cid}/metrics').json()['metrics'] is not None
    # Updating source invalidates all old snapshots and queues fresh extraction.
    edited = client.patch(f'/api/v1/controls/{cid}', headers=header(csrf), json={
        'connection_id': source_b, 'company_id': 3, 'options': {'project_id': 42}})
    assert edited.status_code == 200, edited.text
    assert edited.json()['options']['project_id'] == 42
    assert client.get(f'/api/v1/controls/{cid}/metrics').json()['metrics'] is None
    assert client.get(f'/api/v1/controls/{cid}/sync-status').json()['state'] == 'pending'
    # The in-flight worker wins: callers must retry after it finishes.
    with SessionLocal() as db:
        queued = db.query(models.SyncJob).filter_by(control_id=cid, state='pending').one()
        queued.state = 'running'
        db.commit()
    assert client.patch(f'/api/v1/controls/{cid}', headers=header(csrf), json={
        'company_id': 4}).status_code == 409
    assert client.get('/api/v1/controls').json()[0]['company_id'] == 3
    with SessionLocal() as db:
        db.query(models.SyncJob).filter_by(control_id=cid, state='running').update({'state': 'done'})
        db.commit()
    rule = client.post(f'/api/v1/controls/{cid}/alert-rules', headers=header(csrf), json={
        'metric_code': 'active_projects', 'operator': 'gt', 'threshold': 2, 'severity': 'warning'})
    assert rule.status_code == 201
    changed_kind = client.patch(f'/api/v1/controls/{cid}', headers=header(csrf), json={
        'kind': 'ecommerce', 'company_id': None, 'options': {}})
    assert changed_kind.status_code == 200
    assert changed_kind.json()['kind'] == 'ecommerce'
    assert changed_kind.json()['company_id'] is None
    assert client.get(f'/api/v1/controls/{cid}/alert-rules').json()['rules'] == []
    assert client.patch(f'/api/v1/controls/{cid}', headers=header(csrf), json={
        'kind': 'ecommerce', 'options': {'project_id': 1}}).status_code == 400


def test_catalog_scopes_readers_and_denied_sections():
    from app.odoo import OdooReader, OdooError
    reader = OdooReader.__new__(OdooReader)  # no XMLRPC connection
    reader.uid = 12
    reader.company_ids = {3, 7}
    reader.default_company_id = 3
    calls = []

    def execute(model, method, args, kwargs):
        calls.append((model, method, args, kwargs))
        if model == 'hr.employee':
            raise OdooError('no permission')
        if model == 'res.company':
            return [{'id': 3, 'name': 'Empresa 3'}, {'id': 7, 'name': 'Empresa 7'}]
        if model == 'res.users':
            return [{'id': 12, 'name': 'Trabajador'}]
        return [{'id': 15, 'name': 'Obra'}]
    reader._execute = execute
    data = reader.catalog(7, kind="remote_work")
    assert len(data['companies']) == 2
    assert data['users'][0]['name'] == 'Trabajador'
    assert data['employees'] == [] and data['warnings'] == ['employees']
    assert data['projects'][0]['name'] == 'Obra'
    assert all(row[3]['context']['allowed_company_ids'] == [7] for row in calls)
    assert ('company_id', '=', 7) in calls[-1][2][0]
    start = len(calls)
    simple = reader.catalog(7, kind="ecommerce")
    assert len(calls) == start + 1 and simple["users"] == [] and simple["projects"] == []
    with pytest.raises(OdooError):
        reader.catalog(4)


def test_card_options_do_not_coerce_noninteger_identifiers(client):
    csrf = register(client, 'strict-ids')
    source = add_source(client, csrf)
    for unexpected in ['7', True, 7.0, -2]:
        res = client.post('/api/v1/controls', headers=header(csrf), json={
            'connection_id': source, 'title': 'Prueba', 'kind': 'remote_work',
            'options': {'employee_id': unexpected}})
        assert res.status_code in {400, 422}


def test_filter_project_is_passed_to_both_extractors():
    from app.metrics import installations, remote_work

    class Spy:
        def __init__(self):
            self.calls = []

        def rows(self, model, fields, domain=None, company_id=None, archived=False):
            self.calls.append((model, domain or [], company_id))
            return [], True

    reader = Spy()
    installations(reader, company_id=3, options={'project_id': 41})
    assert ('id', '=', 41) in next(domain for model, domain, _ in reader.calls if model == 'project.project')
    reader = Spy()
    remote_work(reader, company_id=3, options={'assignee_user_id': 10, 'employee_id': 20, 'project_id': 41})
    tasks = next(domain for model, domain, _ in reader.calls if model == 'project.task')
    lines = next(domain for model, domain, _ in reader.calls if model == 'account.analytic.line')
    assert ('project_id', '=', 41) in tasks and ('project_id', '=', 41) in lines
    assert ('user_ids', 'in', [10]) in tasks and ('employee_id', '=', 20) in lines


def test_block_b_history_endpoint_returns_observed_snapshots_only_to_owner(client):
    from app import models
    from datetime import timedelta
    csrf = register(client, 'historian')
    conn_id = add_source(client, csrf)
    cid = add_card(client, csrf, conn_id, 'Mi histórico')
    with SessionLocal() as db:
        owner = db.query(models.User).filter_by(email='historian').one()
        db.add(models.Snapshot(owner_id=owner.id, control_id=cid,
            observed_at=models.now() - timedelta(hours=3), payload={
                'kind': 'ecommerce', 'complete': True,
                'cards': [{'code': 'web_orders', 'label': 'Pedidos', 'value': 5, 'unit': 'pedidos'}],
                'details': [{'secret': 'not-for-history'}]}))
        db.commit()
    rows = client.get(f'/api/v1/controls/{cid}/history?days=7')
    assert rows.status_code == 200 and len(rows.json()['points']) == 1
    assert rows.json()['type'] == 'snapshots_observados'
    assert rows.json()['points'][0]['cards'][0]['value'] == 5
    assert 'not-for-history' not in rows.text
    assert client.get(f'/api/v1/controls/{cid}/history?days=366').status_code == 422
    register(client, 'other-history-owner')
    assert client.get(f'/api/v1/controls/{cid}/history').status_code == 404
