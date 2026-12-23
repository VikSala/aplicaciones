"""Live Odoo profitability is sourced from the Odoo project dashboard, not
from locally reconstructed sales, timesheets or purchase commitments.
"""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from app import db as db_module, models
from app.db import Base, SessionLocal
from app.main import app
from app.config import settings
from app.odoo import OdooReader, OdooError, ALLOWED_METHODS
from app.project_profitability import normalize_panel


def sample_panel():
    return {
        "currency_id": 125,
        "user": {"password": "not-returned"},
        "buttons": [{"action": "admin"}],
        "profitability_labels": {"materials": "Materiales", "billable_manual": "Partes de horas (facturados manualmente)", "purchase_order": "Pedidos de compra"},
        "profitability_items": {
            "revenues": {
                "data": [
                    {"id": "billable_manual", "to_invoice": 0, "invoiced": 1420, "action": {"context": "private"}},
                    {"id": "materials", "to_invoice": 0, "invoiced": 355, "record_ids": [123]},
                ], "total": {"to_invoice": 0, "invoiced": 1775},
            },
            "costs": {
                "data": [
                    {"id": "billable_manual", "to_bill": 0, "billed": -545, "action": {"context": "private"}},
                    {"id": "purchase_order", "to_bill": 0, "billed": -166},
                ], "total": {"to_bill": 0, "billed": -711},
            },
        },
    }


def test_exact_odoo_dashboard_totals_do_not_double_count():
    result = normalize_panel(sample_panel(), {125: "€"})
    assert result["available"] is True
    assert result["currency_symbol"] == "€"
    assert result["revenues"]["rows"][0]["expected"] == 1420
    assert result["costs"]["total"] == {"expected": -711, "pending": 0, "posted": -711}
    assert result["net"] == {"expected": 1064, "pending": 0, "posted": 1064}
    assert "buttons" not in result and "user" not in result
    assert "action" not in str(result) and "record_ids" not in str(result)


def test_missing_profitability_does_not_invent_zero_margin():
    assert normalize_panel({"currency_id": 125}, {})["available"] is False
    with pytest.raises(OdooError):
        normalize_panel({"profitability_items": {"revenues": {"data": [], "total": {}},
            "costs": {"data": [], "total": {"to_bill": 0, "billed": 0}}}}, {})
    with pytest.raises(OdooError):
        normalize_panel({"profitability_items": {"revenues": {"data": [{"id": "x", "to_invoice": 0, "invoiced": float("inf")}],
            "total": {"to_invoice": 0, "invoiced": 0}}, "costs": {"data": [], "total": {"to_bill": 0, "billed": 0}}}}, {})


def test_method_not_allowed_by_general_xmlrpc_gateway():
    assert "get_panel_data" not in ALLOWED_METHODS
    reader = OdooReader.__new__(OdooReader)
    reader.uid = 1
    with pytest.raises(OdooError, match="no permitida"):
        reader._execute("purchase.order", "get_panel_data", [[1]], {})


def test_project_panel_restricted_to_active_project_and_company():
    reader = OdooReader.__new__(OdooReader)
    reader.uid = 99
    reader.company_ids = {3}
    reader.default_company_id = 3
    reader.database = "db"
    reader.password = "secret"
    reader.object = SimpleNamespace(execute_kw=Mock(return_value=sample_panel()))
    reader.rows = Mock(return_value=([{"id": 616, "active": True}], True))
    payload = reader.project_panel_data(616, company_id=3)
    assert payload == sample_panel()
    assert reader.rows.call_args.args[0] == "project.project"
    assert ("id", "=", 616) in reader.rows.call_args.args[2]
    assert ("active", "=", True) in reader.rows.call_args.args[2]
    call = reader.object.execute_kw.call_args.args
    assert call[3] == "project.project"
    assert call[4] == "get_panel_data"
    assert call[5] == [[616]]
    assert reader.object.execute_kw.call_args.args[6]["context"]["allowed_company_ids"] == [3]
    assert reader.object.execute_kw.call_args.args[6]["context"]["lang"] == "es_ES"
    reader.rows.return_value = ([], True)
    with pytest.raises(OdooError):
        reader.project_panel_data(616, company_id=3)
    reader.rows.return_value = ([{"id": 616, "active": False}], True)
    with pytest.raises(OdooError):
        reader.project_panel_data(616, company_id=3)
    with pytest.raises(OdooError):
        reader.project_panel_data(616, company_id=2)
    assert reader.object.execute_kw.call_count == 1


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


def register(http, name):
    response = http.post('/api/v1/auth/register', json={
        'username': name, 'password': 'abc', 'display_name': name, 'invite_code': 'invitacion'
    })
    assert response.status_code == 200
    return http.cookies.get('control_csrf')


def create_control(http, csrf, kind="installations"):
    conn = http.post('/api/v1/odoo-connections', headers={'x-csrf-token': csrf}, json={
        'alias': 'Odoo', 'url': 'https://odoo.example.com', 'database': 'db', 'login': 'reader', 'password': 'secret'
    })
    assert conn.status_code == 201, conn.text
    control = http.post('/api/v1/controls', headers={'x-csrf-token': csrf}, json={
        'title': 'Instalaciones', 'kind': kind, 'connection_id': conn.json()['id'], 'company_id': 3, 'options': {}
    })
    assert control.status_code == 201, control.text
    return control.json()['id']


def snapshot(control_id):
    with SessionLocal() as db:
        c = db.get(models.Control, control_id)
        db.add(models.Snapshot(owner_id=c.owner_id, control_id=control_id, payload={
            'kind': 'installations', 'details': [{'project_id': 616, 'active': True},
                                                  {'project_id': 240, 'active': False}]
        }))
        db.commit()


def test_endpoint_authorized_and_isolated(client, monkeypatch):
    assert client.get('/api/v1/controls/xx/projects/616/profitability').status_code == 401
    csrf = register(client, 'propietario')
    cid = create_control(client, csrf)
    snapshot(cid)
    fake = Mock()
    fake.authenticate.return_value = fake
    fake.project_panel_data.return_value = sample_panel()
    fake.company_ids = {3}
    fake.default_company_id = 3
    fake.rows.return_value = ([{"id": 125, "symbol": "€", "name": "EUR"}], True)
    monkeypatch.setattr('app.main.OdooReader', Mock(return_value=fake))
    r = client.get(f'/api/v1/controls/{cid}/projects/616/profitability')
    assert r.status_code == 200, r.text
    assert r.json()['net']['expected'] == 1064
    assert r.json()['currency_symbol'] == '€'
    assert fake.project_panel_data.call_args.kwargs['company_id'] == 3
    fake.project_panel_data.reset_mock()
    assert client.get(f'/api/v1/controls/{cid}/projects/240/profitability').status_code == 404
    assert client.get(f'/api/v1/controls/{cid}/projects/999/profitability').status_code == 404
    assert fake.project_panel_data.call_count == 0
    other = create_control(client, csrf, 'ecommerce')
    assert client.get(f'/api/v1/controls/{other}/projects/616/profitability').status_code == 404
    register(client, 'otra-cuenta')
    assert client.get(f'/api/v1/controls/{cid}/projects/616/profitability').status_code == 404
