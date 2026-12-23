"""Portable checks of the scheduler and the shared manual/automatic queue."""
from contextlib import nullcontext
from datetime import datetime
from pathlib import Path
from types import ModuleType, SimpleNamespace as NS
from unittest import TestCase, main
from unittest.mock import Mock
import sqlite3
import sys

if __name__ != '__main__':
    raise ImportError('Ejecute este archivo directamente con Python.')

from test_process import w

models = ModuleType('mock_ocu.models')
models.__path__ = [str(Path(__file__).resolve().parents[1] / 'models')]
sys.modules[models.__name__] = models
api = NS(model=lambda f: f, model_create_multi=lambda f: f,
         depends=lambda *args: lambda f: f, constrains=lambda *args: lambda f: f,
         onchange=lambda *args: lambda f: f)
fields = Mock()
sys.modules['odoo'] = NS(api=api, fields=fields, models=NS(Model=object))
sys.modules['odoo.exceptions'] = NS(AccessError=PermissionError, UserError=ValueError,
                                    ValidationError=ValueError)
from mock_ocu.models.configuration import Config, ACTIVE


class Cursor:
    def __init__(self, rows):
        self.rows = rows
        self.db = sqlite3.connect(':memory:')
        self.db.execute('CREATE TABLE ocu_config(id INTEGER, state TEXT, automatic BOOLEAN, next_run TEXT)')

    def execute(self, query, args):
        now, states = args
        assert 'FOR UPDATE SKIP LOCKED' in query and states == ACTIVE
        self.db.execute('DELETE FROM ocu_config')
        for c in self.rows.values():
            self.db.execute('INSERT INTO ocu_config VALUES (?,?,?,?)',
                            (c.id, c.state, c.automatic, str(c.next_run) if c.next_run else None))
        query = query.replace('FOR UPDATE SKIP LOCKED', '').replace('NOT IN %s', 'NOT IN (?,?,?)')
        self.result = self.db.execute(query.replace('%s', '?'), (str(now), *states))

    def fetchall(self):
        return self.result.fetchall()

    def savepoint(self):
        return nullcontext()


class Local(Config):
    def __init__(self, cid):
        self.id = cid
        self.company_id = NS(id=cid)
        self.runner_id = NS(id=cid+10, active=True, share=False, tz='Europe/Madrid',
                            company_ids=[self.company_id], has_group=lambda group: True)
        self.state, self.result = 'ready', b'previous'
        self.automatic, self.daily_hour, self.last_auto_at = True, 8.5, False
        self.files = dict.fromkeys(w.FILES, b'file')
        self.env = Mock()
        self.env.user, self.env.uid = self.runner_id, self.runner_id.id
        self.queue = Mock()
        self.env.__getitem__ = lambda s, k: self.queue if k == 'ocu.job' else NS(has_access=lambda op: True)
        self._compute_next_run()

    def __iter__(self):
        yield self

    def __getitem__(self, key):
        return self.files[key]

    def _lock_idle(self):
        assert self.state not in ACTIVE

    def ensure_one(self):
        return self

    def with_user(self, runner):
        assert runner is self.runner_id
        return self

    def with_context(self, ctx, **kw):
        assert ctx == {} and kw['allowed_company_ids'] == [self.company_id.id]
        return self

    def _status(self, **vals):
        vars(self).update(vals)
        if 'last_auto_at' in vals:
            self._compute_next_run()


class Schedule(TestCase):
    def setUp(self):
        fields.Datetime.now.return_value = datetime(2026, 12, 23, 6)
        self.cfg = Local(1)
        self.rows = {1: self.cfg}
        cursor = Cursor(self.rows)
        self.addCleanup(cursor.db.close)
        self.service = NS(env=NS(cr=cursor), flush_model=Mock(),
                          browse=lambda ids: [self.rows[i] for i in ids])

    def tick(self, hour=7, minute=30, day=23):
        fields.Datetime.now.return_value = datetime(2026, 12, day, hour, minute)
        Config._schedule(self.service)

    def test_once_and_reuse_saved_books(self):
        self.tick(7, 29)
        self.assertEqual(self.cfg.state, 'ready')
        self.tick()
        self.assertEqual(self.cfg.state, 'queued')
        self.assertEqual(self.cfg.requester_id, 11)
        self.cfg.state = 'done'
        self.tick(8)
        self.cfg.queue.sudo().with_context().create.assert_called_once_with({'config_id': 1})
        self.tick(day=24)
        self.assertEqual(self.cfg.queue.sudo().with_context().create.call_count, 2)

    def test_manual_keeps_schedule_and_defers_busy_slot(self):
        deadline = self.cfg.next_run
        self.cfg.action_update()
        self.assertEqual(self.cfg.next_run, deadline)
        self.tick()
        self.assertFalse(self.cfg.last_auto_at)
        self.cfg.state = 'done'
        self.tick(7, 35)
        self.assertEqual(self.cfg.next_run, datetime(2026, 12, 24, 7, 30))
        self.assertEqual(self.cfg.queue.sudo().with_context().create.call_count, 2)

    def test_disabled(self):
        self.cfg.automatic = False
        self.cfg._compute_next_run()
        self.tick()
        self.assertFalse(self.cfg.next_run)
        self.cfg.queue.sudo.assert_not_called()

    def test_missing_book_isolated_by_company(self):
        self.rows[2] = Local(2)
        self.cfg.files['stock'] = False
        self.tick()
        self.assertEqual(self.cfg.state, 'error')
        self.assertIn('Stock completo', self.cfg.summary)
        self.assertEqual(self.cfg.result, b'previous')
        self.assertEqual(self.rows[2].requester_id, 12)
        self.cfg.files['stock'] = b'new'
        self.tick(9)
        self.cfg.queue.sudo.assert_not_called()
        self.tick(day=24)
        self.assertEqual(self.cfg.state, 'queued')

    def test_inactive_runner(self):
        self.cfg.runner_id.active = False
        self.tick()
        self.cfg.queue.sudo.assert_not_called()
        self.assertEqual(self.cfg.state, 'error')
        self.assertEqual(self.cfg.next_run, datetime(2026, 12, 24, 7, 30))

    def test_revoked_manager(self):
        self.cfg.runner_id.has_group = lambda group: False
        self.tick()
        self.cfg.queue.sudo.assert_not_called()
        self.assertIn('permisos', self.cfg.summary)

    def test_late_restart_and_rescheduling(self):
        self.tick(10, day=26)
        self.cfg.state = 'done'
        self.cfg.daily_hour = 20
        self.cfg._compute_next_run()
        self.tick(20, day=26)
        self.assertEqual(self.cfg.next_run, datetime(2026, 12, 27, 19))
        self.cfg.queue.sudo().with_context().create.assert_called_once()


main()
