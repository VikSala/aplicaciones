"""Bounded 12-month E-Commerce extraction, truncation and incremental reuse."""
from datetime import date, timedelta
from app.metrics import ecommerce, rolling_cutoff
from app.config import settings
from app.odoo import OdooReader
from app.models import SourceReadCache, now
from tests.test_block_b import state, wrap, SimulatedOdoo


def test_calendar_month_cutoff_handles_leap_days():
    assert rolling_cutoff(12, date(2024, 2, 29)) == date(2023, 2, 28)
    assert rolling_cutoff(12, date(2026, 10, 20)) == date(2025, 10, 20)


def test_recent_odoo_selection_capped_before_read(monkeypatch):
    reader = OdooReader.__new__(OdooReader)
    monkeypatch.setattr(reader, '_domain', lambda model, domain, cid: domain)
    monkeypatch.setattr(reader, 'context', lambda company_id=None: {})
    calls = []
    def execute(model, method, args, kwargs):
        calls.append((method, kwargs))
        return [9, 8, 7]  # only IDs; do not fetch older headers
    monkeypatch.setattr(reader, '_execute', execute)
    monkeypatch.setattr(reader, 'rows', lambda model, fields, domain, company_id=None:
                        ([{'id': oid} for oid in domain[0][2]], True))
    rows, complete = reader.recent_orders(['id'], [('date_order', '>=', '2025-10-20 00:00:00')], limit=2)
    assert [r['id'] for r in rows] == [9, 8] and not complete
    assert calls[0][1]['order'] == 'date_order desc, id desc'
    assert calls[0][1]['limit'] == 3


def test_line_budget_stops_before_reading_and_reports_partial(monkeypatch):
    from tests.test_block_c import Source
    class Budgeted(Source):
        def __init__(self):
            super().__init__()
            self.lines_read = 0
        def recent_orders(self, fields, domain, company_id=None, *, limit=5000):
            assert domain[0][0] == 'date_order' and limit == 5000
            return self.data['sale.order'], True
        def count(self, model, domain=None, company_id=None):
            return 10_000 if model == 'sale.order.line' else 0
        def rows(self, model, fields, domain=None, company_id=None, archived=False):
            if model == 'sale.order.line':
                self.lines_read += 1
            return super().rows(model, fields, domain, company_id, archived)
    source = Budgeted()
    monkeypatch.setattr(settings, 'ecommerce_max_lines', 100)
    result = ecommerce(source)
    assert source.lines_read == 0
    assert result['complete'] is False
    assert result['commerce']['lines_truncated']
    assert not result['commerce']['lines_available']
    assert not result['commerce']['channel_views']['manual']['top_products']
    assert not any(card['code'] == 'units_ordered' for card in result['cards'])
    assert next(card['value'] for card in result['cards'] if card['code'] == 'manual_confirmed') == 1


def test_truncated_orders_not_misrepresented_as_complete(monkeypatch):
    from tests.test_block_c import Source
    class Truncated(Source):
        def recent_orders(self, fields, domain, company_id=None, *, limit=5000):
            return self.data['sale.order'][:2], False
    result = ecommerce(Truncated())
    assert result['complete'] is False
    assert result['commerce']['orders_truncated']
    assert result['commerce']['orders_analyzed'] == 2
    assert any('COBERTURA PARCIAL' in warning for warning in result['warnings'])
    assert not result['commerce']['channel_views']['all']['top_products']


def test_temporal_comparison_cannot_reach_outside_rolling_window():
    from app.temporal import period_metrics
    from tests.test_block_c import Source
    data = ecommerce(Source())
    cutoff = date.fromisoformat(data['commerce']['period_from'])
    outside = period_metrics(data, cutoff - timedelta(days=1), cutoff, compare='none')
    assert not outside['available'] and outside['reason'] == 'fuera_de_cobertura'
    inside = period_metrics(data, cutoff + timedelta(days=5), cutoff + timedelta(days=10), compare='year')
    assert inside['available'] and inside['previous'] is None
    assert any('Comparación omitida' in message for message in inside['notes'])


class RecentOdoo(SimulatedOdoo):
    def _search(self, domain, cid=3, archived=False):
        rows = super()._search([term for term in domain if term[0] != 'date_order'], cid, archived)
        for name, operator, threshold in domain:
            if name == 'date_order':
                rows = [r for r in rows if (r.get('date_order') or '') >= threshold]
        return rows
    def _execute(self, model, method, args, kwargs):
        self.searches += 1
        rows = self._search(args[0], kwargs['context']['allowed_company_ids'][0])
        if 'date_order' in kwargs.get('order', ''):
            rows.sort(key=lambda x: (x['date_order'], x['id']), reverse=True)
        else:
            rows.sort(key=lambda x: x['id'])
        return [r['id'] for r in rows[:kwargs['limit']]]


def recent_row(id, date_order, write_date='2026-10-19 10:00:00'):
    return {'id': id, 'date_order': date_order, 'write_date': write_date,
            'amount_untaxed': id * 10, 'company_id': 3, 'active': True}


def test_incremental_recent_orders_reuse_and_truncation(state):
    db, owner, conn, _ = state
    od = RecentOdoo([
        recent_row(1, '2026-09-01 10:00:00'),
        recent_row(2, '2026-10-01 10:00:00'),
        recent_row(3, '2026-10-10 10:00:00'),
    ])
    fields = ['id', 'date_order', 'amount_untaxed']
    domain = [('date_order', '>=', '2025-10-20 00:00:00')]
    start = now() - timedelta(seconds=10)
    first = wrap(db, owner, conn, od, start)
    rows, complete = first.recent_orders(fields, domain, limit=2)
    assert not complete and [r['id'] for r in rows] == [3, 2]
    assert set(od.read_ids) == {2, 3}
    db.commit()
    od.read_ids.clear()
    shared = wrap(db, owner, conn, od, start)
    rows, complete = shared.recent_orders(fields, domain, limit=2)
    assert not complete and [r['id'] for r in rows] == [3, 2]
    assert od.read_ids == [] and shared.counts['reused'] == 1
    od.records.append(recent_row(4, '2026-10-15 12:00:00', '2026-10-20 10:00:00'))
    od.read_ids.clear()
    next_reader = wrap(db, owner, conn, od, now() + timedelta(seconds=1))
    rows, complete = next_reader.recent_orders(fields, domain, limit=2)
    assert not complete and [r['id'] for r in rows] == [4, 3]
    assert 4 in od.read_ids and 2 not in [r['id'] for r in rows]
    assert next_reader.counts['removed'] == 1
    assert db.query(SourceReadCache).count() == 1
