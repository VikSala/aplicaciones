"""Integration with Odoo 18 on an isolated database, using simulated product backends."""
import base64
from datetime import datetime
from unittest.mock import patch, Mock

from odoo import fields
from odoo.tests import TransactionCase, tagged
from odoo.exceptions import UserError, ValidationError

from .test_process import Demo, docs, local
from ..models import configuration


@tagged('post_install', '-at_install')
class TestCommercial(TransactionCase):
    def setUp(self):
        super().setUp()
        model = self.env['ocu.config']
        self.cfg = model.browse(model.open_config()['res_id'])
        self.job = self.env['ocu.job'].sudo()
        self.remote = Demo()
        self.remote.company = self.env.company.id
        self.remote.variants[0]['default_code'] = '001'
        self.remote.stock = Mock(return_value=local())
        self.cfg.write({key: base64.b64encode(data) for key,data in docs().items()})

    def test_daily_run(self):
        self.env.user.tz = 'Europe/Madrid'
        self.assertFalse(self.cfg.automatic)
        with patch.object(fields.Datetime, 'now', return_value=datetime(2026, 12, 23, 6)):
            self.cfg.write(dict(automatic=True, runner_id=self.env.uid, daily_hour=8.5))
            self.assertEqual(self.cfg.next_run, datetime(2026, 12, 23, 7, 30))
            self.job._cron()
            self.assertEqual(self.cfg.state, 'ready')
        with patch.object(fields.Datetime, 'now', return_value=datetime(2026, 12, 23, 7, 30)), \
                patch.object(type(self.job), '_db', return_value=self.remote):
            for _ in range(6):
                self.job._cron()
                if self.cfg.state in ('done', 'error'):
                    break
            self.assertEqual(self.cfg.state, 'done', self.cfg.summary)
            self.assertEqual(self.cfg.requester_id, self.env.user)
            self.assertEqual(self.cfg.result_name, 'Excel_Base.xlsx')
            self.assertEqual(self.cfg.next_run, datetime(2026, 12, 24, 7, 30))
            self.cfg.daily_hour = 10.25
            self.assertEqual(self.cfg.next_run, datetime(2026, 12, 24, 9, 15))
            self.job._cron()
            self.assertEqual(self.cfg.state, 'done')
            self.cfg.automatic = False
            self.assertFalse(self.cfg.next_run)

    def test_missing_book_advances_once(self):
        self.env.user.tz = 'Europe/Madrid'
        with patch.object(fields.Datetime, 'now', return_value=datetime(2026, 12, 23, 6)):
            self.cfg.write(dict(automatic=True, runner_id=self.env.uid, daily_hour=8, stock=False))
        with patch.object(fields.Datetime, 'now', return_value=datetime(2026, 12, 23, 7)):
            self.job._cron()
            self.assertIn('Stock completo', self.cfg.summary)
            self.assertEqual(self.cfg.state, 'error')
            self.assertEqual(self.cfg.next_run, datetime(2026, 12, 24, 7))
            self.assertFalse(self.job.search_count([('config_id', '=', self.cfg.id)]))

    def test_invalid_hour(self):
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            self.cfg.write({'daily_hour': 24.0})

    def test_job(self):
        self.cfg.action_update()
        with self.assertRaises(UserError), self.env.cr.savepoint():
            self.cfg.action_update()
        with self.assertRaises(UserError), self.env.cr.savepoint():
            self.cfg.write({'page': False})
        with patch.object(type(self.job), '_db', return_value=self.remote):
            for _ in range(5):
                self.job._cron()
                if self.cfg.state in ('done','error'):
                    break
        self.assertEqual(self.cfg.state, 'done', self.cfg.summary)
        self.assertEqual(self.cfg.result_name, 'Excel_Base.xlsx')
        self.assertTrue(self.cfg.result)
        self.assertEqual(self.remote.templates[0]['x_transit_stock_custom'], 2)

    def test_connection_roles(self):
        model = self.env['ocu.connection']
        self.assertEqual(set(dict(model.fields_get(['role'])['role']['selection'])), {'target', 'legacy'})
        for name in ('ALM', 'RedIce'):
            model.create(dict(config_id=self.cfg.id, role='target', name=name, enabled=False))
        vals = dict(config_id=self.cfg.id, role='legacy', name='Odoo 16', url='')
        model.create(vals)
        with self.assertRaises(UserError), self.env.cr.savepoint():
            model.create(vals)

    def test_blank_legacy(self):
        connection = self.env['ocu.connection'].create(dict(
            config_id=self.cfg.id, role='legacy', name='Auxiliar', url=''))
        self.assertFalse(connection.url)
        self.assertEqual(connection.remote_company, 2)
        connection.write(dict(url='https://test.invalid/', login='test', db='demo', password='test-only'))
        self.assertFalse(connection.password)
        self.assertTrue(connection.has_key)
        with patch.object(configuration, 'Client') as client:
            client.return_value.ctx = {}
            client.return_value.company = 2
            self.assertTrue(connection._backend().legacy)
            self.assertTrue(client.return_value.ctx['active_test'])
        connection.write({'url': False})
        self.assertFalse(connection.has_key)

    def test_bad_document(self):
        self.cfg.write({'stock': base64.b64encode(b'not an XLSX')})
        self.cfg.action_update()
        with patch.object(type(self.job), '_db') as backend:
            self.job._cron()
            backend.assert_not_called()
        self.assertEqual(self.cfg.state, 'error')
        self.assertIn('Stock completo', self.cfg.summary)
