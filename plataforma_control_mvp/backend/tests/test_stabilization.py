"""Fase 5: DB readiness, job recovery, retry cadence, and sensitive HTTP headers."""
from datetime import timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from app import models, worker
from app.db import Base, SessionLocal, database_dsn
from app.main import app
from app.config import settings


@pytest.fixture
def store(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'phase5.db'}", connect_args={"check_same_thread": False})
    original_bind = SessionLocal.kw.get('bind')
    SessionLocal.configure(bind=engine)
    Base.metadata.create_all(engine)
    monkeypatch.setattr('app.main.engine', engine)
    with TestClient(app) as client:
        yield engine, client
    SessionLocal.configure(bind=original_bind)
    engine.dispose()


def control_in_db():
    with SessionLocal() as db:
        u = models.User(email='worker_test', display_name='Worker', password_hash='hash')
        db.add(u)
        db.flush()
        co = models.Connection(owner_id=u.id, alias='Origen', url='https://example.com',
                               database='odoo', login='user', password_ciphertext='cipher')
        db.add(co)
        db.flush()
        ctl = models.Control(owner_id=u.id, connection_id=co.id, kind='ecommerce', title='E-commerce', options={})
        db.add(ctl)
        db.commit()
        return u.id, ctl.id


def test_postgres_password_with_reserved_characters():
    password = 'A!@:#/%?&+ñ'
    url = database_dsn(SimpleNamespace(db_host='db', db_port=5432, db_name='control',
                                       db_user='control', db_password=password, database_url='sqlite:///old.db'))
    assert url.password == password
    assert url.host == 'db'
    assert '%40' in url.render_as_string(hide_password=False)
    assert database_dsn(SimpleNamespace(db_host='', database_url='sqlite:///old.db')) == 'sqlite:///old.db'


def test_readiness_and_no_cache_headers(store, monkeypatch):
    _, client = store
    healthy = client.get('/api/v1/ready')
    assert healthy.status_code == 200 and healthy.json() == {'status': 'ready'}
    assert healthy.headers['cache-control'] == 'no-store'
    assert healthy.headers['x-frame-options'] == 'DENY'
    assert healthy.headers['x-content-type-options'] == 'nosniff'
    assert client.get('/api/v1/health').json()['version'] == '1.0.2'

    class FailedEngine:
        def connect(self):
            raise RuntimeError('top_secret_database_error')
    monkeypatch.setattr('app.main.engine', FailedEngine())
    unhealthy = client.get('/api/v1/ready')
    assert unhealthy.status_code == 503
    assert 'top_secret_database_error' not in unhealthy.text


def test_recover_interrupted_jobs_and_keep_recent_running(store, monkeypatch):
    _, cid = control_in_db()
    now = models.now()
    monkeypatch.setattr(settings, 'sync_stale_seconds', 300)
    with SessionLocal() as db:
        owner = db.get(models.Control, cid).owner_id
        jobs = [
            models.SyncJob(owner_id=owner, control_id=cid, state='running',
                           started_at=now - timedelta(minutes=8)),
            models.SyncJob(owner_id=owner, control_id=cid, state='running',
                           started_at=now - timedelta(seconds=12)),
            models.SyncJob(owner_id=owner, control_id=cid, state='running', started_at=None),
        ]
        db.add_all(jobs)
        db.commit()
        ids = [j.id for j in jobs]
    with SessionLocal() as db:
        assert worker.recover_stale_jobs(db, current=now) == 2
        db.commit()
        assert [(db.get(models.SyncJob, jid).state) for jid in ids] == ['error','running','error']
        assert db.get(models.SyncJob, ids[0]).error_code == 'worker_interrupted'


def test_failed_sync_is_not_requeued_every_poll_but_manual_sync_remains_possible(store, monkeypatch):
    _, cid = control_in_db()
    monkeypatch.setattr(settings, 'sync_interval_seconds', 900)
    with SessionLocal() as db:
        owner = db.get(models.Control, cid).owner_id
        db.add(models.SyncJob(owner_id=owner, control_id=cid, state='error',
                              error_code='OdooError', ended_at=models.now()))
        db.commit()
    worker.enqueue_due()
    with SessionLocal() as db:
        assert db.query(models.SyncJob).filter_by(control_id=cid).count() == 1
    # Completed failed job is now older than the configured retry interval.
    with SessionLocal() as db:
        row = db.query(models.SyncJob).filter_by(control_id=cid).first()
        row.ended_at = models.now() - timedelta(minutes=20)
        db.commit()
    worker.enqueue_due()
    with SessionLocal() as db:
        assert db.query(models.SyncJob).filter_by(control_id=cid, state='pending').count() == 1
    worker.enqueue_due()
    with SessionLocal() as db:
        assert db.query(models.SyncJob).filter_by(control_id=cid, state='pending').count() == 1


def test_worker_writes_one_snapshot_and_finishes_job(store, monkeypatch):
    _, cid = control_in_db()
    with SessionLocal() as db:
        owner = db.get(models.Control, cid).owner_id
        job = models.SyncJob(owner_id=owner, control_id=cid, state='running', started_at=models.now())
        db.add(job)
        db.commit()
        jid = job.id

    class FakeReader:
        def __init__(self, *args):
            pass
        def authenticate(self):
            return self

    monkeypatch.setattr(worker, 'OdooReader', FakeReader)
    monkeypatch.setattr(worker, 'decrypt', lambda _: 'secret')
    monkeypatch.setattr(worker, 'extract', lambda *_: {'kind': 'ecommerce', 'complete': True, 'cards': []})
    worker.process_job(jid)
    worker.process_job(jid)  # a repeated delivery cannot create a duplicate snapshot
    with SessionLocal() as db:
        assert db.get(models.SyncJob, jid).state == 'done'
        assert db.query(models.Snapshot).filter_by(control_id=cid).count() == 1
