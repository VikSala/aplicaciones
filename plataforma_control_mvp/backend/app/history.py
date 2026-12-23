"""Snapshot retention: 48h detailed, 30d hourly, 365d daily.

Kept timestamps indicate *when the platform observed metrics*, not Odoo
business event dates. Existing snapshots are preserved where possible.
"""
from datetime import timedelta, timezone

from app.models import Snapshot, now


def retain_history(db, control_id, *, current=None):
    current = current or now()
    # Only IDs and timestamps: loading the full JSON payload for installations
    # would make retention very expensive as the historical set grows.
    rows = (db.query(Snapshot.id, Snapshot.observed_at).filter_by(control_id=control_id)
            .order_by(Snapshot.observed_at.desc(), Snapshot.id.desc()).all())
    recent, hourly, daily = 0, set(), set()
    to_remove = []
    for snapshot_id, stamp in rows:
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        age = current - stamp
        if age < timedelta(0):
            age = timedelta(0)
        if age <= timedelta(hours=48) and recent < 256:
            recent += 1
            continue
        if age <= timedelta(days=30):
            hour = stamp.strftime('%Y-%m-%dT%H')
            if hour not in hourly:
                hourly.add(hour)
                continue
        elif age <= timedelta(days=365):
            day = stamp.strftime('%Y-%m-%d')
            if day not in daily:
                daily.add(day)
                continue
        to_remove.append(snapshot_id)
    # Batch deletion avoids hydrating the old JSON payloads.
    for offset in range(0, len(to_remove), 500):
        batch = to_remove[offset:offset + 500]
        db.query(Snapshot).filter(Snapshot.id.in_(batch)).delete(synchronize_session=False)
    return len(to_remove)


def history_points(db, *, owner_id, control_id, days=30, channel="all"):
    start = now() - timedelta(days=days)
    rows = (db.query(Snapshot).filter_by(owner_id=owner_id, control_id=control_id)
            .filter(Snapshot.observed_at >= start)
            .order_by(Snapshot.observed_at.asc(), Snapshot.id.asc()).all())
    result = []
    for snap in rows:
        payload = snap.payload or {}
        cards = payload.get('cards', [])
        if payload.get('kind') == 'ecommerce' and channel != 'all':
            view = ((payload.get('commerce') or {}).get('channel_views') or {}).get(channel)
            if not view:  # Old snapshot cannot be attributed to a channel.
                continue
            cards = view.get('cards', [])
        result.append({'observed_at': snap.observed_at.isoformat(),
                       'complete': bool(payload.get('complete', False)),
                       'cards': [{'code': card['code'], 'value': card['value'],
                                  'label': card['label'], 'unit': card['unit']}
                                 for card in cards
                                 if all(k in card for k in ('code', 'value', 'label', 'unit'))]})
    return result
