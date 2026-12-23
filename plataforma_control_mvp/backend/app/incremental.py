"""Safe cross-card read reuse and incremental XML-RPC refresh.

The source cache is private to an owner, connection, authenticated Odoo uid,
company permissions, domain, field set, and active_test context. The only
Odoo operations are read-only. IDs are reconciled *each refresh* to handle
archived/deleted/filtered-out rows; changed rows use write_date inclusive.
"""
import hashlib
import json
from datetime import timezone
from sqlalchemy import text

from app.config import settings
from app.models import SourceReadCache, now
from app.odoo import OdooError


def scope_key(reader, owner_id, connection_id, model, fields, domain, company_id, archived, credential_fingerprint=None):
    selected = company_id if company_id is not None else reader.default_company_id
    scope = {
        'owner': owner_id, 'connection': connection_id,
        'url': reader.url, 'database': reader.database, 'login': reader.login,
        'uid': reader.uid, 'permitted_companies': sorted(reader.company_ids),
        'credential_fingerprint': credential_fingerprint,
        'company': selected, 'model': model, 'fields': list(fields),
        'domain': domain or [], 'archived': archived, 'max_records': settings.max_sync_records,
    }
    value = json.dumps(scope, ensure_ascii=True, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(value.encode()).hexdigest()


def lock_connection(db, owner_id, connection_id):
    """Only one worker writes source caches of a connection at a time (Postgres).

    No schema locks; transaction scoped. SQLite used in tests has one worker.
    """
    if db.get_bind().dialect.name == 'postgresql':
        token = hashlib.sha256(f'{owner_id}:{connection_id}'.encode()).digest()
        signed = int.from_bytes(token[:8], 'big', signed=True)
        db.execute(text('SELECT pg_advisory_xact_lock(:key)'), {'key': signed})


def utc(dt):
    return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


class IncrementalReader:
    def __init__(self, reader, db, *, owner_id, connection_id, requested_at, credential_fingerprint=None):
        self.reader = reader
        self.db = db
        self.owner_id = owner_id
        self.connection_id = connection_id
        self.requested_at = requested_at
        self.credential_fingerprint = credential_fingerprint
        self.counts = {'reused': 0, 'incremental': 0, 'full': 0, 'changed': 0, 'removed': 0}

    def __getattr__(self, name):
        return getattr(self.reader, name)

    def _full(self, model, fields, domain, company_id, archived):
        # write_date is an Odoo technical field, used only for the private cache.
        requested = list(dict.fromkeys([*fields, 'id', 'write_date']))
        try:
            data, complete = self.reader.rows(model, requested, domain, company_id=company_id, archived=archived)
        except OdooError:
            # Some models/custom ACLs cannot read write_date. Do NOT cache: a
            # full read is safer than silently returning stale values.
            data, complete = self.reader.rows(model, fields, domain, company_id=company_id, archived=archived)
            return data, complete, None
        return data, complete, True

    @staticmethod
    def _visible(records, fields):
        allowed = set(fields) | {'id'}
        return [{k: v for k, v in row.items() if k in allowed} for row in records]

    def recent_orders(self, fields, domain, company_id=None, *, limit=5000):
        """Bounded rolling order cache, reconciling the most recent N IDs each time.

        A change to the rolling date boundary creates a new private cache scope.
        IDs dropped by the cap, deleted or archived are removed. Within the
        window, only changed/new rows are fetched after the initial read.
        """
        limit = max(1, min(int(limit), settings.max_sync_records))
        scope = company_id if company_id is not None else self.reader.default_company_id
        self.reader.context(scope)
        key = scope_key(self.reader, self.owner_id, self.connection_id,
            'sale.order:recent', fields, [domain, ['limit', limit, 'date_order desc, id desc']],
            scope, False, self.credential_fingerprint)
        base = self.reader._domain('sale.order', domain, scope)
        ctx = self.reader.context(scope)
        ids = self.reader._execute('sale.order', 'search', [base], {
            'context': ctx, 'order': 'date_order desc, id desc', 'limit': limit + 1})
        selected = ids[:limit]
        active = set(selected)
        complete = len(ids) <= limit
        cached = self.db.get(SourceReadCache, key)
        prior = {r['id']: r for r in cached.rows_payload if type(r.get('id')) is int} if cached else {}
        if cached and utc(cached.synced_at) >= utc(self.requested_at) and set(prior) == active:
            self.counts['reused'] += 1
            return self._visible([prior[i] for i in selected], fields), complete

        def read_selected(wanted):
            if not wanted:
                return []
            requested = list(dict.fromkeys([*fields, 'id', 'write_date']))
            found = []
            for start in range(0, len(wanted), 250):
                chunk = wanted[start:start + 250]
                part, ok = self.reader.rows('sale.order', requested,
                    [('id', 'in', chunk)], company_id=scope)
                if not ok or {r['id'] for r in part} != set(chunk):
                    raise OdooError('Los pedidos cambiaron durante la sincronización; se reintentará')
                found.extend(part)
            return found

        try:
            if cached and cached.cursor:
                # The inclusive watermark catches same-second Odoo edits.
                # More than N changed IDs? Refresh all N rather than miss edits.
                changed = self.reader._execute('sale.order', 'search', [base + [
                    ('write_date', '>=', cached.cursor)]], {
                    'context': ctx, 'order': 'id asc', 'limit': limit + 1})
                needed = selected if len(changed) > limit else sorted(
                    (active - set(prior)) | (set(changed) & active))
                fetched = read_selected(needed)
                merged = {i: row for i, row in prior.items() if i in active}
                merged.update({r['id']: r for r in fetched})
                removed = len(set(prior) - active)
                self.counts['incremental'] += 1
            else:
                fetched = read_selected(selected)
                merged = {r['id']: r for r in fetched}
                removed = 0
                self.counts['full'] += 1
            if set(merged) != active:
                raise OdooError('Selección incompleta de pedidos')
        except OdooError:
            # No stale cache on failed read. ACL denying write_date is handled
            # by safe full reads, but other errors remain transactional failures.
            raise

        if cached is None:
            cached = SourceReadCache(key=key, owner_id=self.owner_id, connection_id=self.connection_id)
            self.db.add(cached)
        cached.rows_payload = [merged[i] for i in selected]
        cached.cursor = max([cached.cursor or ''] + [r.get('write_date') or '' for r in fetched]) or '1970-01-01 00:00:00'
        cached.synced_at = now()
        self.counts['changed'] += len(fetched)
        self.counts['removed'] += removed
        return self._visible(cached.rows_payload, fields), complete

    def rows(self, model, fields, domain=None, company_id=None, *, archived=False):
        scope = company_id if company_id is not None else self.reader.default_company_id
        # Enforce the company constraint EVEN if serving a warm cache.
        self.reader.context(scope, archived=archived)
        key = scope_key(self.reader, self.owner_id, self.connection_id,
                        model, fields, domain, scope, archived, self.credential_fingerprint)
        cached = self.db.get(SourceReadCache, key)
        if cached and utc(cached.synced_at) >= utc(self.requested_at):
            self.counts['reused'] += 1
            return self._visible(cached.rows_payload, fields), True

        if cached and cached.cursor:
            # Lightweight ID reconciliation catches *both* archived and deleted
            # records. Do not use search_count as an approximation of row IDs.
            base = self.reader._domain(model, domain, scope)
            ctx = self.reader.context(scope, archived=archived)
            ids = self.reader._execute(model, 'search', [base], {
                'context': ctx, 'order': 'id asc', 'limit': settings.max_sync_records + 1})
            if len(ids) > settings.max_sync_records:
                self.counts['full'] += 1
                # A previously complete cache must NOT remain reusable after
                # this source crosses the configured record limit.
                self.db.delete(cached)
                return self.reader.rows(model, fields, domain, company_id=scope, archived=archived)
            active = set(ids)
            prior = {row['id']: row for row in cached.rows_payload if type(row.get('id')) is int}
            removed = set(prior) - active
            changes = self.reader._execute(model, 'search', [base + [('write_date', '>=', cached.cursor)]], {
                'context': ctx, 'order': 'id asc', 'limit': settings.max_sync_records + 1})
            # Read rows whose write_date ties the high-water mark too; Odoo timestamps
            # are second-resolution and ignoring ties loses edits in the same second.
            need = (active - set(prior)) | (set(changes) & active)
            new_rows = []
            for offset in range(0, len(need), 500):
                batch = sorted(need)[offset:offset + 500]
                data, complete = self.reader.rows(model, list(dict.fromkeys([*fields, 'id', 'write_date'])),
                    list(domain or []) + [('id', 'in', batch)], company_id=scope, archived=archived)
                if not complete:
                    raise OdooError('Extracción incremental incompleta')
                new_rows.extend(data)
            # Concurrent edits or security changes between ID search and read
            # invalidate the scan; never persist a half-reconciled result.
            got = {item['id'] for item in new_rows}
            if got != need:
                raise OdooError('Los registros cambiaron durante la sincronización; se reintentará')
            merged = {id_: row for id_, row in prior.items() if id_ in active}
            merged.update({row['id']: row for row in new_rows})
            cursor = max([cached.cursor] + [row.get('write_date') or '' for row in new_rows])
            cached.rows_payload = [merged[id_] for id_ in sorted(merged)]
            cached.cursor = cursor
            cached.synced_at = now()
            self.counts['incremental'] += 1
            self.counts['changed'] += len(new_rows)
            self.counts['removed'] += len(removed)
            return self._visible(cached.rows_payload, fields), True

        data, complete, supports_incremental = self._full(model, fields, domain, scope, archived)
        self.counts['full'] += 1
        if complete and supports_incremental:
            cursor = max((row.get('write_date') or '' for row in data), default='')
            # Empty tables can begin incremental mode: newcomers are found by IDs.
            cursor = cursor or '1970-01-01 00:00:00'
            if cached is None:
                cached = SourceReadCache(key=key, owner_id=self.owner_id,
                                         connection_id=self.connection_id)
                self.db.add(cached)
            cached.rows_payload = data
            cached.cursor = cursor
            cached.synced_at = now()
        return self._visible(data, fields), complete
