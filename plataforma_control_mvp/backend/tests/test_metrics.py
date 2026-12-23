from app.metrics import ecommerce, installations, remote_work
from app.odoo import analytic_ids, validate_odoo_url
from app.config import settings
import pytest


class FakeReader:
    def __init__(self, data):
        self.data = data

    def rows(self, model, fields, domain=None, company_id=None, archived=False):
        return self.data.get(model, []), True


def test_ecommerce_true_false_exclusive():
    result = ecommerce(FakeReader({"sale.order": [
        {"id": 1, "state": "sale", "is_ecommerce": False, "date_order": "2026-10-12", "amount_untaxed": 10, "currency_id": [1, "EUR"]},
        {"id": 2, "state": "sale", "is_ecommerce": True, "date_order": "2026-10-13", "amount_untaxed": 20, "currency_id": [1, "EUR"]},
        {"id": 3, "state": "draft", "is_ecommerce": True, "date_order": "2026-10-14", "amount_untaxed": 20, "currency_id": [1, "EUR"]}]}))
    cards = {x["code"]: x["value"] for x in result["cards"]}
    assert cards["web_orders"] == 2
    assert cards["web_confirmed"] == 1
    assert cards["manual_confirmed"] == 1
    assert cards["order_value_web_1"] == 20


def test_analytic_distribution_multiplan():
    assert analytic_ids({"204": 100}) == ({204}, False)
    assert analytic_ids({"204,718": 100}) == ({204, 718}, True)
    assert analytic_ids({"204": 50, "718": 50}) == ({204, 718}, True)


def test_installations_active_and_conflicts():
    result = installations(FakeReader({
        "project.project": [{"id": 10, "active": True, "stage_id": [4, "En ejecución"], "account_id": [20, "x"]},
                             {"id": 11, "active": False, "account_id": [21, "y"]}],
        "purchase.order": [{"id": 1, "project_id": [10, "x"], "state": "purchase", "currency_id": [125, "EUR"], "amount_untaxed": 100}],
        "account.analytic.line": [{"id": 1, "project_id": [11, "y"], "employee_id": [1, "a"], "unit_amount": 5}],
        "purchase.order.line": [{"id": 2, "order_id": [1, "X"], "analytic_distribution": {"21": 100}}]
    }))
    cards = {x["code"]: x["value"] for x in result["cards"]}
    assert cards["active_projects"] == 1
    assert "archived_projects" not in cards
    assert cards["purchase_conflicts"] == 0  # archived account no longer in active lookup
    assert [x["project_id"] for x in result["details"]] == [10]
    assert result["details"][0]["stage_name"] == "En ejecución"
    assert result["details"][0]["stage_id"] == 4


def test_remote_does_not_assign_logged_hours_from_task_responsibility():
    result = remote_work(FakeReader({
        "project.task": [{"id": 1, "state": "1_done"}],
        "account.analytic.line": [{"id": 2, "employee_id": False, "unit_amount": 70}]
    }), options={"assignee_user_id": 3})
    cards = {x["code"]: x["value"] for x in result["cards"]}
    assert cards["candidate_logged_hours"] == 0
    assert any("no por empleado" in x for x in result["warnings"])


def test_url_requires_allowlist_and_http_optin(monkeypatch):
    monkeypatch.setattr(settings, "allowed_odoo_hosts", "odoo.ejemplo.es")
    monkeypatch.setattr(settings, "allow_insecure_odoo_http", False)
    assert validate_odoo_url("https://odoo.ejemplo.es:8069") == "https://odoo.ejemplo.es:8069"
    with pytest.raises(ValueError):
        validate_odoo_url("http://odoo.ejemplo.es:8069")
    with pytest.raises(ValueError):
        validate_odoo_url("https://127.0.0.1")
    with pytest.raises(ValueError):
        validate_odoo_url("https://odoo.ejemplo.es:8069/evil")


def test_ecommerce_resolves_currency_symbol_without_hardcoding_id():
    result = ecommerce(FakeReader({
        "sale.order": [{"id": 1, "state": "sale", "is_ecommerce": True,
                        "currency_id": [125, "EUR"], "amount_untaxed": 25}],
        "res.currency": [{"id": 125, "name": "EUR", "symbol": "€"}],
    }))
    value = next(c for c in result["cards"] if c["code"] == "order_value_web_125")
    assert value["unit"] == "€"
    assert "moneda 125" not in value["label"]


def test_installations_currency_symbol_and_no_archived_count():
    result = installations(FakeReader({
        "project.project": [{"id": 1, "name": "Primero", "active": True,
                             "stage_id": [2, "Finalizado y cobrado"], "account_id": [22, "Analítica"]},
                            {"id": 2, "name": "Oculto", "active": False, "account_id": [23, "Otra"]}],
        "purchase.order": [{"id": 10, "project_id": [1, "Primero"], "state": "purchase",
                            "currency_id": [125, "EUR"], "amount_untaxed": 45}],
        "res.currency": [{"id": 125, "name": "EUR", "symbol": "€"}],
    }))
    assert len(result["details"]) == 1
    assert result["details"][0]["commitments"] == [{"currency_symbol": "€", "amount_untaxed": 45.0}]
    assert result["details"][0]["stage_name"] == "Finalizado y cobrado"


def test_installations_stages_translate_known_odoo_names_but_preserve_custom():
    from app.metrics import installation_stage_name
    assert installation_stage_name(1, 'To Do') == 'Pendientes'
    assert installation_stage_name(2, 'In Progress') == 'En ejecución'
    assert installation_stage_name(3, 'Done') == 'Finalizado y cobrado'
    assert installation_stage_name(6, 'Finalizado y pasado a cobro') == 'Finalizado y pasado a cobro'
    assert installation_stage_name(11, 'Done') == 'Done'  # Never rewrite unrelated Odoo stage IDs.
    assert installation_stage_name(3, 'Cancelado') == 'Cancelado'  # No blind ID remapping.


def test_installations_sort_by_write_date_not_purchase_count_or_creation():
    reader = FakeReader({
        'project.project': [
            {'id': 1, 'name': 'Creado ahora, editado antes', 'active': True, 'create_date': '2026-10-19 12:00:00',
             'write_date': '2026-10-19 12:00:00', 'stage_id': [1, 'To Do']},
            {'id': 5, 'name': 'Editado más recientemente', 'active': True, 'create_date': '2025-01-01 11:00:00',
             'write_date': '2026-10-20 10:00:00', 'stage_id': [2, 'In Progress']},
            {'id': 2, 'name': 'Intermedio', 'active': True, 'create_date': '2026-10-01 08:00:00',
             'write_date': '2026-10-20 09:00:00', 'stage_id': [3, 'Done']},
            {'id': 50, 'name': 'Archivado', 'active': False, 'write_date': '2026-10-20 19:00:00'},
        ],
        'purchase.order': [
            {'id': x, 'project_id': [1, 'Creado ahora, editado antes'], 'state': 'purchase'}
            for x in range(10)
        ],
        'project.task': [
            {'id': 7, 'project_id': [5, 'Editado más recientemente'], 'is_closed': True},
            {'id': 8, 'project_id': [5, 'Editado más recientemente'], 'is_closed': False},
            {'id': 9, 'project_id': [50, 'Archivado'], 'is_closed': False},
        ],
    })
    result = installations(reader)
    assert [p['project_id'] for p in result['details']] == [5, 2, 1]
    assert [p['stage_name'] for p in result['details']] == ['En ejecución', 'Finalizado y cobrado', 'Pendientes']
    assert result['details'][0]['task_count'] == 2
    assert result['details'][0]['closed_tasks'] == 1
    assert result['details'][0]['write_date'] == '2026-10-20 10:00:00'
    assert {c['code']: c['value'] for c in result['cards']}['active_projects'] == 3
    assert result['details'][-1]['purchase_orders'] == 10  # Purchases no longer drive sort order.


def test_installations_task_access_unavailable_degrades_safely():
    from app.odoo import OdooError
    class TaskDenied(FakeReader):
        def rows(self, model, fields, domain=None, company_id=None, archived=False):
            if model == 'project.task':
                raise OdooError('no access')
            return super().rows(model, fields, domain, company_id, archived)
    result = installations(TaskDenied({'project.project': [
        {'id': 100, 'name': 'Obra', 'active': True, 'write_date': '2026-10-20 12:00:00'},
    ]}))
    assert result['details'][0]['task_count'] is None
    assert not result['complete']
    assert any('tareas del proyecto' in w for w in result['warnings'])


def test_installations_write_date_is_pulled_from_odoo():
    class RecordingReader(FakeReader):
        calls = []
        def rows(self, model, fields, domain=None, company_id=None, archived=False):
            self.calls.append((model, fields, domain))
            return super().rows(model, fields, domain, company_id, archived)
    reader = RecordingReader({'project.project': [{'id': 10, 'active': True}]})
    installations(reader)
    fields = next(f for m, f, _ in reader.calls if m == 'project.project')
    assert 'write_date' in fields and 'create_date' in fields
    project_calls = [d for m, _, d in reader.calls if m == 'project.project']
    assert project_calls == [[('active', '=', True)]]
    task_calls = [d for m, _, d in reader.calls if m == 'project.task']
    assert task_calls == [[('project_id', 'in', [10])]]
