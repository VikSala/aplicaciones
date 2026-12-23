"""Poll durable queue in Postgres. One worker recommended in MVP."""
import logging
import time
from datetime import timedelta
from pathlib import Path
from sqlalchemy import select, or_
from app.config import settings
from app.db import init_db, SessionLocal
from app.models import Control, Connection, SyncJob, Snapshot, SourceReadCache, CalendarReminderDelivery, now
from app.odoo import OdooReader
from app.security import decrypt
from app.metrics import extract
from app.incremental import IncrementalReader, lock_connection
from app.history import retain_history
import hashlib
from app.alerts import evaluate_rules
from app.notifications import enqueue_due_digests, mail_ready, claim_delivery, process_delivery
from app.calendar_delivery import enqueue_calendar_reminders, claim_reminder, process_reminder

log = logging.getLogger("control.worker")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


def recover_stale_jobs(db, current=None):
    """Retire jobs from a worker killed mid-sync; do not leave cards stuck running."""
    current = current or now()
    stale_before = current - timedelta(seconds=max(settings.sync_stale_seconds, 60))
    stale = db.query(SyncJob).filter(
        SyncJob.state == "running",
        or_(SyncJob.started_at < stale_before, SyncJob.started_at.is_(None)),
    ).all()
    for job in stale:
        job.state = "error"
        job.error_code = "worker_interrupted"
        job.ended_at = current
    return len(stale)


def enqueue_due():
    with SessionLocal() as db:
        current = now()
        recover_stale_jobs(db, current)
        # Bounded lifetime of private row caches after cards/filters change.
        # Long-term chart history is stored separately in snapshots.
        db.query(SourceReadCache).filter(
            SourceReadCache.synced_at < current - timedelta(days=7)).delete()
        controls = db.query(Control).all()
        for control in controls:
            pending = db.query(SyncJob).filter(SyncJob.control_id == control.id,
                                                SyncJob.state.in_(["pending", "running"])).first()
            if pending:
                continue
            latest = db.query(Snapshot).filter_by(control_id=control.id).order_by(Snapshot.observed_at.desc()).first()
            # Do not hammer a broken Odoo endpoint every five seconds when a
            # sync fails (or a worker restarts). Manual sync bypasses cooldown.
            recent_attempt = db.query(SyncJob).filter_by(control_id=control.id).order_by(
                SyncJob.created_at.desc()).first()
            if (recent_attempt and recent_attempt.ended_at and
                    recent_attempt.ended_at.replace(tzinfo=None) >
                    (current - timedelta(seconds=max(settings.sync_interval_seconds, 60))).replace(tzinfo=None)):
                continue
            if not latest or latest.observed_at.replace(tzinfo=None) < (
                    current - timedelta(seconds=settings.sync_interval_seconds)).replace(tzinfo=None):
                db.add(SyncJob(owner_id=control.owner_id, control_id=control.id))
        db.commit()


def claim_job():
    with SessionLocal() as db:
        # PostgreSQL SKIP LOCKED prevents different workers picking the same job.
        job = db.execute(select(SyncJob).where(SyncJob.state == "pending").order_by(SyncJob.created_at)
                         .with_for_update(skip_locked=True).limit(1)).scalars().first()
        if not job:
            return None
        job.state = "running"
        job.started_at = now()
        jid = job.id
        db.commit()
        return jid


def process_job(jid):
    with SessionLocal() as db:
        job = db.get(SyncJob, jid)
        if not job or job.state != "running":
            return
        control = db.get(Control, job.control_id)
        if not control:
            job.state, job.error_code, job.ended_at = "error", "control_missing", now()
            db.commit()
            return
        connection = db.get(Connection, control.connection_id)
        try:
            if not connection or connection.owner_id != control.owner_id:
                raise ValueError("connection_missing")
            reader = OdooReader(connection.url, connection.database, connection.login,
                                decrypt(connection.password_ciphertext)).authenticate()
            # Serialize cache updates for the same source across workers. A
            # queued second card may reuse data obtained *after* it was queued.
            lock_connection(db, control.owner_id, connection.id)
            incremental = IncrementalReader(reader, db, owner_id=control.owner_id,
                connection_id=connection.id, requested_at=job.created_at,
                credential_fingerprint=hashlib.sha256(connection.password_ciphertext.encode()).hexdigest())
            result = extract(control.kind, incremental, control.company_id, control.options)
            # Sync counts are diagnostic only: never expose cached Odoo records.
            result['sync_reads'] = dict(incremental.counts)
            db.add(Snapshot(owner_id=control.owner_id, control_id=control.id, payload=result))
            db.flush()
            evaluate_rules(db, control, result)
            retain_history(db, control.id)
            job.state, job.error_code = "done", None
            log.info("sync completed control=%s kind=%s", control.id, control.kind)
        except Exception as exc:
            # Roll back any partial source cache, snapshot or alert writes.
            db.rollback()
            job = db.get(SyncJob, jid)
            # NEVER log exception text; Odoo faults can contain origin data.
            job.state, job.error_code = "error", type(exc).__name__[:100]
            log.warning("sync error control=%s class=%s", control.id, type(exc).__name__)
        job.ended_at = now()
        db.commit()


def main():
    init_db()
    heartbeat = Path("/tmp/control_worker_heartbeat")
    next_calendar_scan = 0.0
    next_calendar_cleanup = 0.0
    while True:
        # Touch before processing jobs: consecutive jobs must not falsely mark
        # a healthy busy worker as unhealthy.
        try:
            heartbeat.touch()
        except OSError:
            pass
        try:
            enqueue_due()
            jid = claim_job()
            if jid:
                process_job(jid)
            # Calendar reminder queue is independent of Odoo sync and SMTP digests.
            if time.monotonic() >= next_calendar_cleanup:
                with SessionLocal() as db:
                    db.query(CalendarReminderDelivery).filter(
                        CalendarReminderDelivery.state.in_(['sent', 'skipped', 'failed']),
                        CalendarReminderDelivery.created_at < now() - timedelta(days=90),
                    ).delete(synchronize_session=False)
                    db.commit()
                next_calendar_cleanup = time.monotonic() + 86400
            # Scan every 30 seconds instead of re-reading up to 7 days of
            # calendar events on every five-second Odoo worker iteration.
            if time.monotonic() >= next_calendar_scan:
                with SessionLocal() as db:
                    enqueue_calendar_reminders(db)
                    db.commit()
                next_calendar_scan = time.monotonic() + 30
            with SessionLocal() as db:
                reminder_id = claim_reminder(db)
            if reminder_id:
                with SessionLocal() as db:
                    process_reminder(db, reminder_id)
            # No outbound email unless explicitly configured with TLS.
            if mail_ready():
                with SessionLocal() as db:
                    enqueue_due_digests(db)
                    db.commit()
                with SessionLocal() as db:
                    mail_id = claim_delivery(db)
                if mail_id:
                    with SessionLocal() as db:
                        process_delivery(db, mail_id)
                if jid or mail_id or reminder_id:
                    continue
            elif jid or reminder_id:
                continue
        except Exception as exc:
            log.error("worker iteration failed class=%s", type(exc).__name__)
        time.sleep(max(settings.worker_poll_seconds, 1))


if __name__ == "__main__":
    main()
