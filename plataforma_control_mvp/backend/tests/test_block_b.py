"""Incremental/scope/retention tests without a live Odoo instance."""
from datetime import timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.db import Base
from app.incremental import IncrementalReader, scope_key
from app.history import retain_history, history_points
from app.models import Connection, Control, Snapshot, SourceReadCache, User, now
from app.odoo import OdooError


class SimulatedOdoo:
    """Read-only Odoo with visible IDs, write_date, and active_test semantics."""
    uid = 9
    company_ids = {3, 7}
    default_company_id = 3
    url = 'https://odoo.example.com'
    database = 'ose'
    login = 'reader'

    def __init__(self, records):
        self.records = records
        self.searches = 0
        self.read_ids = []
        self.block_write_date = False

    def context(self, company_id=None, *, archived=False):
        cid = company_id if company_id is not None else self.default_company_id
        if cid not in self.company_ids:
            raise OdooError('Compañía no permitida')
        return {'allowed_company_ids': [cid], 'active_test': not archived}

    def _domain(self, model, domain, company_id):
        cid = company_id if company_id is not None else self.default_company_id
        return list(domain or []) + [('company_id', '=', cid)]

    def _search(self, domain, cid=3, archived=False):
        def qualifies(row):
            if row['company_id'] != cid or (not archived and not row.get('active', True)):
                return False
            for key, op, val in domain:
                if key == 'write_date':
                    if op == '>=' and row.get('write_date', '') < val:
                        return False
                elif op == '=' and row.get(key) != val:
                    return False
                elif op == 'in' and row.get(key) not in val:
                    return False
            return True
        return [r for r in self.records if qualifies(r)]

    def _execute(self, model, method, args, kwargs):
        assert method == 'search' and model == 'sale.order'
        self.searches += 1
        cid = kwargs['context']['allowed_company_ids'][0]
        archived = not kwargs['context'].get('active_test', True)
        ids = [row['id'] for row in self._search(args[0], cid, archived)]
        return sorted(ids)[:kwargs['limit']]

    def rows(self, model, fields, domain=None, company_id=None, *, archived=False):
        assert model == 'sale.order'
        if self.block_write_date and 'write_date' in fields:
            raise OdooError('Campo no accesible')
        cid = company_id if company_id is not None else self.default_company_id
        rows = self._search(domain or [], cid, archived)
        self.read_ids.extend(row['id'] for row in rows)
        return [
            {field: row[field] for field in fields if field in row} for row in rows[:settings.max_sync_records]
        ], len(rows) <= settings.max_sync_records


@pytest.fixture
def state(tmp_path):
    db_engine = create_engine(f"sqlite:///{tmp_path / 'cache.db'}")
    Base.metadata.create_all(db_engine)
    factory = sessionmaker(bind=db_engine, expire_on_commit=False)
    with factory() as db:
        owner = User(email='testcache', display_name='Cache', password_hash='hash')
        db.add(owner); db.flush()
        connection = Connection(owner_id=owner.id, alias='Odoo', url='https://odoo.example.com',
            database='ose', login='reader', password_ciphertext='cipher')
        db.add(connection); db.flush()
        card = Control(owner_id=owner.id, connection_id=connection.id, title='Tarjeta', kind='ecommerce')
        db.add(card); db.commit()
        yield db, owner, connection, card
    db_engine.dispose()


def item(id, write='2026-10-20 10:00:00', active=True, company=3, value=10):
    return {'id': id, 'company_id': company, 'write_date': write,
            'active': active, 'amount_untaxed': value, 'state': 'sale'}


def wrap(db, owner, connection, reader, requested_at):
    return IncrementalReader(reader, db, owner_id=owner.id, connection_id=connection.id,
                             credential_fingerprint='digest', requested_at=requested_at)


def test_new_modified_and_identical_timestamp_updates_are_refreshed(state):
    db, owner, conn, _ = state
    od = SimulatedOdoo([item(1), item(2)])
    first = wrap(db, owner, conn, od, now())
    assert [r['id'] for r in first.rows('sale.order', ['id', 'amount_untaxed'])[0]] == [1, 2]
    assert od.read_ids == [1, 2]
    db.commit()
    # Same-second edits must still be fetched (inclusive write_date).
    od.records[0]['amount_untaxed'] = 99
    od.records.append(item(3, '2026-10-20 10:01:00'))
    od.read_ids.clear()
    next_card = wrap(db, owner, conn, od, now() + timedelta(seconds=1))
    rows, complete = next_card.rows('sale.order', ['id', 'amount_untaxed'])
    assert complete and {r['id']: r['amount_untaxed'] for r in rows} == {1: 99, 2: 10, 3: 10}
    assert set(od.read_ids) == {1, 2, 3}
    assert next_card.counts['full'] == 0 and next_card.counts['incremental'] == 1
    assert all('write_date' not in r for r in rows)


def test_shared_reads_when_both_jobs_were_queued_before_first_sync(state):
    db, owner, conn, _ = state
    reader = SimulatedOdoo([item(10)])
    queued = now() - timedelta(seconds=5)
    a = wrap(db, owner, conn, reader, queued)
    a.rows('sale.order', ['id', 'state'])
    reader.read_ids.clear()
    b = wrap(db, owner, conn, reader, queued)
    data, complete = b.rows('sale.order', ['id', 'state'])
    assert complete and data[0]['id'] == 10
    assert reader.read_ids == [] and reader.searches == 0
    assert b.counts['reused'] == 1


def test_archive_delete_and_changed_domain_are_reconciled(state):
    db, owner, conn, _ = state
    reader = SimulatedOdoo([item(1), item(2), item(3), item(4)])
    fields = ['id', 'state']
    wrap(db, owner, conn, reader, now()).rows('sale.order', fields, [('state', '=', 'sale')])
    db.commit()
    reader.records[0]['active'] = False  # archived
    reader.records = [r for r in reader.records if r['id'] != 2]  # deleted
    reader.records[1]['state'] = 'cancel'  # no longer matches domain
    reader.read_ids.clear()
    nxt = wrap(db, owner, conn, reader, now() + timedelta(seconds=1))
    rows, complete = nxt.rows('sale.order', fields, [('state', '=', 'sale')])
    assert complete and [r['id'] for r in rows] == [4]
    assert nxt.counts['removed'] == 3
    # The cache is recalculated with the active/current IDs, not stale records.
    assert [r['id'] for r in db.query(SourceReadCache).one().rows_payload] == [4]


def test_archived_scope_and_company_permissions_never_share_cache(state):
    db, owner, conn, _ = state
    reader = SimulatedOdoo([item(1), item(2, active=False), item(3, company=7)])
    fields = ['id', 'state']
    first = wrap(db, owner, conn, reader, now())
    first.rows('sale.order', fields)
    second = wrap(db, owner, conn, reader, now())
    rows, _ = second.rows('sale.order', fields, archived=True)
    assert [r['id'] for r in rows] == [1, 2]
    rows, _ = second.rows('sale.order', fields, company_id=7)
    assert [r['id'] for r in rows] == [3]
    with pytest.raises(OdooError):
        second.rows('sale.order', fields, company_id=99)
    assert db.query(SourceReadCache).count() == 3
    outsider_key = scope_key(reader, 'another-owner', conn.id, 'sale.order',
        fields, None, 3, False, 'digest')
    assert db.get(SourceReadCache, outsider_key) is None
    other_cred = scope_key(reader, owner.id, conn.id, 'sale.order',
        fields, None, 3, False, 'other-digest')
    assert db.get(SourceReadCache, other_cred) is None


def test_incomplete_data_is_not_cached_or_reused(state, monkeypatch):
    db, owner, conn, _ = state
    reader = SimulatedOdoo([item(1), item(2), item(3)])
    monkeypatch.setattr(settings, 'max_sync_records', 2)
    first = wrap(db, owner, conn, reader, now())
    rows, complete = first.rows('sale.order', ['id'])
    assert not complete and len(rows) == 2
    assert db.query(SourceReadCache).count() == 0
    again = wrap(db, owner, conn, reader, now())
    again.rows('sale.order', ['id'])
    assert again.counts['reused'] == 0


def test_fallback_for_models_without_write_date_access(state):
    db, owner, conn, _ = state
    reader = SimulatedOdoo([item(1)])
    reader.block_write_date = True
    first = wrap(db, owner, conn, reader, now())
    assert first.rows('sale.order', ['id'])[1]
    assert db.query(SourceReadCache).count() == 0


def test_history_keeps_48h_detail_30d_hourly_and_365d_daily(state):
    db, owner, _, card = state
    # Fix the bucket boundary to avoid a flaky expectation when tests run
    # during the first six minutes of an hour.
    base = now().replace(minute=30, second=0, microsecond=0)
    def snap(hours_ago):
        db.add(Snapshot(owner_id=owner.id, control_id=card.id,
            observed_at=base - timedelta(hours=hours_ago), payload={
              'cards': [{'code': 'one', 'label': 'Ejemplo', 'unit': 'u', 'value': hours_ago}],
              'complete': True}))
    for hours in (0, 0.1, 6, 47, 50, 50.1, 70, 70.1, 24 * 40, 24 * 40 + 1,
                  24 * 200, 24 * 200 + 3, 24 * 370):
        snap(hours)
    db.flush()
    assert retain_history(db, card.id, current=base) == 5
    assert db.query(Snapshot).filter_by(control_id=card.id).count() == 8
    points = history_points(db, owner_id=owner.id, control_id=card.id, days=365)
    assert len(points) == 8 and points[0]['cards'][0]['code'] == 'one'
    assert 'daily' not in points[0]  # Do not leak per-record source-cache data.


def test_history_scoped_to_owner(state):
    db, owner, _, card = state
    db.add(Snapshot(owner_id=owner.id, control_id=card.id, payload={'cards': [], 'complete': True}))
    db.commit()
    assert history_points(db, owner_id='unauthorized', control_id=card.id) == []


def test_worker_with_two_cards_reuses_rows_and_keeps_snapshot_payload_private(state, monkeypatch):
    from app import worker
    from app.db import SessionLocal
    from app.models import SyncJob

    db, owner, conn, card = state
    second = Control(owner_id=owner.id, connection_id=conn.id, title='Otra', kind='ecommerce')
    db.add(second); db.flush()
    queued_time = now() - timedelta(seconds=3)
    for ctl in (card, second):
        db.add(SyncJob(owner_id=owner.id, control_id=ctl.id,
            state='running', created_at=queued_time, started_at=now()))
    db.commit()
    od = SimulatedOdoo([item(1), item(2)])
    monkeypatch.setattr(worker, 'OdooReader', lambda *_args: type('Authenticated', (), {
        'authenticate': lambda self: od})())
    monkeypatch.setattr(worker, 'decrypt', lambda _value: 'secret')

    def extract(kind, reader, cid, options):
        rows, complete = reader.rows('sale.order', ['id', 'amount_untaxed'], company_id=cid)
        return {'kind': kind, 'complete': complete,
                'cards': [{'code': 'sales', 'label': 'Ventas', 'unit': '€',
                           'value': sum(r['amount_untaxed'] for r in rows)}]}
    monkeypatch.setattr(worker, 'extract', extract)
    old_bind = SessionLocal.kw.get('bind')
    SessionLocal.configure(bind=db.get_bind())
    try:
        for ctl in (card, second):
            job = db.query(SyncJob).filter_by(control_id=ctl.id).one()
            worker.process_job(job.id)
        db.expire_all()
        jobs = db.query(SyncJob).all()
        assert all(j.state == 'done' for j in jobs)
        assert len(od.read_ids) == 2  # The second job reused the first extraction.
        snapshots = db.query(Snapshot).all()
        assert len(snapshots) == 2
        assert any(s.payload['sync_reads']['reused'] == 1 for s in snapshots)
        assert all('rows_payload' not in s.payload for s in snapshots)
    finally:
        SessionLocal.configure(bind=old_bind)


def test_worker_failure_rolls_back_uncommitted_cache_and_snapshot(state, monkeypatch):
    from app import worker
    from app.db import SessionLocal
    from app.models import SyncJob

    db, owner, conn, ctl = state
    job = SyncJob(owner_id=owner.id, control_id=ctl.id, state='running', started_at=now())
    db.add(job); db.commit()
    od = SimulatedOdoo([item(7)])
    monkeypatch.setattr(worker, 'OdooReader', lambda *_args: type('Authenticated', (), {
        'authenticate': lambda self: od})())
    monkeypatch.setattr(worker, 'decrypt', lambda _value: 'secret')

    def broken(_kind, reader, *_args):
        reader.rows('sale.order', ['id'])
        raise OdooError('Error de Odoo: detalles sensibles')
    monkeypatch.setattr(worker, 'extract', broken)
    old_bind = SessionLocal.kw.get('bind')
    SessionLocal.configure(bind=db.get_bind())
    try:
        worker.process_job(job.id)
        db.expire_all()
        assert db.get(SyncJob, job.id).state == 'error'
        assert db.query(Snapshot).count() == 0
        assert db.query(SourceReadCache).count() == 0
    finally:
        SessionLocal.configure(bind=old_bind)
