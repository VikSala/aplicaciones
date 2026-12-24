"""Integration suite for an isolated Odoo database. No external service is contacted."""
from unittest.mock import patch
from lxml import etree
from odoo.tests import TransactionCase, tagged
from odoo.exceptions import UserError, ValidationError
from .. import engine as e
from ..models.transfer import BASIC
from .test_engine import Fake, contact


class Destination(Fake):
    def fields(self, model):
        if model == e.PARTNER:
            return dict.fromkeys(list(BASIC) + e.IDENTITY + ['category_id', 'user_id',
                                 'country_id', 'state_id'], {})
        return super().fields(model)

    def create(self, model, vals):
        if model == e.PARTNER:
            vals = dict(contact(100 + len(self.rows[model]), category_id=[], country_id=False, state_id=False, user_id=False), **vals)
        return super().create(model, vals)


@tagged('post_install', '-at_install')
class TestContactsSync(TransactionCase):
    def setUp(self):
        super().setUp()
        self.cfg = self.env['ocos.config'].create({'company_id': self.env.company.id})
        self.target = self.env['ocos.target'].create({
            'name': 'Prueba', 'url': 'https://test.invalid', 'db': 'test', 'login': 'sync',
            'password': 'simulation-only', 'config_id': self.cfg.id, 'enabled': True, 'banks': False, 'images': False})
        self.run_model = self.env['ocos.run']
        self.events = self.env['ocos.event']
        self.p = self.env['res.partner'].create({'name': 'Contacto de prueba', 'phone': '111'})
        self.remote = Destination()
        mock_client = patch.object(type(self.target), '_client', return_value=self.remote)
        mock_client.start()
        self.addCleanup(mock_client.stop)

    def test_password_change_and_blank_preserves_secret(self):
        credential = self.target._credential()
        self.assertTrue(credential.secret)
        value = '  Prueba ñ &<>  '
        self.target.write({'password': value})
        self.assertEqual(self.target._credential(), credential)
        self.assertEqual(credential.secret, value)
        self.target.write({'name': 'Otro nombre', 'password': False})
        self.target.write({'password': ''})
        self.target.invalidate_recordset()
        self.assertFalse(self.target.password)
        self.assertTrue(self.target.has_key)
        self.assertEqual(self.target._credential().secret, value)
        self.assertFalse(self.target._fields['password'].trim)

    def test_password_required_for_enabled_target(self):
        new = self.env[self.target._name].create({
            'name': 'Sin acceso', 'url': 'https://other.invalid', 'db': 'other',
            'login': 'sync', 'config_id': self.cfg.id, 'enabled': False})
        self.assertFalse(new.has_key)
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            new.write({'enabled': True})
        new.write({'enabled': True, 'password': '  nueva  '})
        self.assertTrue(new.has_key)
        self.assertEqual(new._credential().secret, '  nueva  ')

    def test_remote_http_target(self):
        target = self.env['ocos.target'].create({
            'name': 'HTTP', 'config_id': self.cfg.id, 'url': 'http://192.0.2.20:8069/',
            'db': 'other', 'login': 'sync', 'enabled': False})
        self.assertEqual(target.url, 'http://192.0.2.20:8069')

    def test_daily_pending_schedule(self):
        from datetime import datetime
        from odoo import fields
        runner = self.env['ocos.run'].sudo()
        self.env.user.tz = 'Europe/Madrid'
        self.assertNotIn('interval', self.cfg._fields)
        domain = [('company_id', '=', self.cfg.company_id.id), ('automatic', '=', True)]
        with patch.object(fields.Datetime, 'now', return_value=datetime(2026, 12, 23, 6, 30)):
            self.cfg.write(dict(automatic=True, runner_id=self.env.uid, daily_hour=8.5))
            self.assertEqual(self.cfg.next_run, datetime(2026, 12, 23, 7, 30))
            runner._schedule()
            self.assertFalse(runner.search_count(domain))
        with patch.object(fields.Datetime, 'now', return_value=datetime(2026, 12, 23, 7, 30)):
            runner.with_context(default_started=fields.Datetime.now())._schedule()
            run = runner.search(domain)
            self.assertEqual(len(run), 1)
            self.assertEqual(run.mode, 'pending')
            self.assertTrue(run.include_delete)
            self.assertIn(self.target, run.job_ids.target_id)
            self.assertEqual(self.cfg.next_run, datetime(2026, 12, 24, 7, 30))
            run.state = 'done'
            self.cfg.daily_hour = 10.25
            self.assertEqual(self.cfg.next_run, datetime(2026, 12, 24, 9, 15))
            runner._schedule()
            self.assertEqual(runner.search_count(domain), 1)
            self.cfg.automatic = False
            self.assertFalse(self.cfg.next_run)

    def _check_daily_history(self):
        from datetime import datetime
        from odoo import fields
        runner = self.env['ocos.run'].sudo()
        self.env.user.tz = 'Europe/Madrid'
        with patch.object(fields.Datetime, 'now', return_value=datetime(2026, 12, 23, 6)):
            self.cfg.write(dict(automatic=True, runner_id=self.env.uid, daily_hour=8))
        with patch.object(fields.Datetime, 'now', return_value=datetime(2026, 12, 23, 7)):
            runner.with_context(default_started=fields.Datetime.now())._schedule()
            runner._schedule()
            runs = runner.search([('company_id', '=', self.env.company.id), ('automatic', '=', True)])
            self.assertEqual(len(runs), 1)
            self.assertEqual(runs.user_id, self.env.user)
            self.assertEqual(runs.mode, 'pending')
            self.assertTrue(runs.finished)
            self.assertEqual(self.cfg.next_run, datetime(2026, 12, 24, 7))
            self.assertFalse(self.remote.ops)
            return runs

    def test_quiet_day_is_logged(self):
        self.events.search([('target_id', '=', self.target.id)]).unlink()
        previous = self.target.last_ok
        run = self._check_daily_history()
        self.assertEqual(run.state, 'done')
        self.assertEqual(run.summary, 'Sin cambios pendientes.')
        self.assertTrue(run.job_ids.done)
        self.assertEqual(self.target.last_ok, previous)

    def test_excluded_events_are_kept(self):
        events = self.events.search([('target_id', '=', self.target.id)])
        self.assertTrue(events)
        self.cfg.user_ids = self.env.ref('base.user_root' if self.env.uid != 1 else 'base.user_admin')
        run = self._check_daily_history()
        self.assertEqual(run.state, 'done')
        self.assertIn('autores seleccionados', run.summary)
        self.assertEqual(events.exists(), events)

    def test_no_enabled_targets_is_visible(self):
        self.target.enabled = False
        run = self._check_daily_history()
        self.assertEqual(run.state, 'warning')
        self.assertFalse(run.job_ids)
        self.assertIn('destinos habilitados', run.summary)

    def test_daily_bad_time(self):
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            self.cfg.write(dict(daily_hour=24.0))

    def test_wizard_scopes(self):
        wizard = self.env['ocos.wizard']
        self.assertEqual(list(dict(wizard.fields_get(['mode'])['mode']['selection'])),
                         ['single', 'pending'])
        self.assertEqual(wizard.default_get(['mode'])['mode'], 'single')
        self.assertNotIn('preview', wizard._fields)
        with self.assertRaises(UserError):
            self.run_model._start(self.env.company.id, self.env.uid, self.target.ids, 'full')
        with self.assertRaises(UserError):
            self.run_model._start(self.env.company.id, self.env.uid, self.target.ids, 'single')

    def test_retired_jobs_leave_pending_events_untouched(self):
        events = self.events.search([('target_id', '=', self.target.id)])
        self.assertTrue(events)
        for mode, preview in [('full', False), ('single', True), ('pending', True)]:
            run = self.run_model._start(self.env.company.id, self.env.uid, self.target.ids,
                                      'single', pid=self.p.id)
            run.write(dict(mode=mode, preview=preview))
            run.job_ids._batch()
            self.assertTrue(run.job_ids.done)
            self.assertEqual(run.job_ids.skipped, 1)
            self.assertFalse(self.remote.ops)
            self.assertEqual(events.exists(), events)
            run._finish()
            with self.assertRaisesRegex(UserError, 'histórica'):
                run.action_retry()

    def execute_job(self, mode='single'):
        run = self.run_model._start(self.env.company.id, self.env.uid, self.target.ids,
                                   mode, pid=self.p.id if mode == 'single' else False)
        for _ in range(10):
            run.job_ids._batch()
            if run.job_ids.done:
                break
        self.assertTrue(run.job_ids.done)
        run._finish()
        return run

    def test_password_and_invalid_url(self):
        self.assertFalse(self.target.password)
        self.assertTrue(self.target.has_key)
        with self.assertRaises(ValidationError):
            self.env['ocos.target'].create({'name': 'Otra', 'url': 'http://example.invalid/web',
                'db': 'test', 'login': 'sync', 'config_id': self.cfg.id})

    def test_notes_are_plain_xmlrpc_strings(self):
        self.p.comment = '<p>Instalación</p>'
        self.execute_job()
        self.assertIs(type(self.remote.rows[e.PARTNER][0]['comment']), str)
        self.p.comment = '<p>Modificación</p>'
        self.execute_job()
        self.assertIn('Modificación', self.remote.rows[e.PARTNER][0]['comment'])

    def test_write_and_delete(self):
        self.assertTrue(self.events.search_count([('source_id', '=', self.p.id)]))
        self.execute_job()
        self.assertEqual(len(self.remote.rows[e.PARTNER]), 1)
        self.p.phone = '222'
        self.execute_job('pending')
        self.assertEqual(self.remote.rows[e.PARTNER][0]['phone'], '222')
        self.p.unlink()
        self.execute_job('pending')
        self.assertFalse(self.remote.rows[e.PARTNER])

    def test_single_deleted_remote_contact(self):
        self.assertEqual(self.execute_job().job_ids.created, 1)
        links = self.env['ocos.link']
        domain = [('source_id', '=', self.p.id), ('target_id', '=', self.target.id)]
        link = links.search(domain)
        self.assertEqual(link.remote_id, 100)
        self.remote.rows[e.PARTNER] = [contact(88, name='Otro', vat=False, email=False)]
        self.remote.ops.clear()
        self.assertEqual(self.execute_job().job_ids.created, 1)
        self.assertEqual(links.search(domain), link)
        self.assertEqual(link.remote_id, 101)
        self.assertEqual(self.execute_job().job_ids.unchanged, 1)

    def test_contact_button_in_header(self):
        view = self.p.get_view(view_id=self.env.ref('base.view_partner_form').id, view_type='form')
        root = etree.fromstring(view['arch'].encode())
        self.assertEqual(len(root.xpath("//button[@name='action_ocos_sync']")), 1)
        buttons = root.xpath("/form/header/button[@name='action_ocos_sync']")
        self.assertEqual(len(buttons), 1)
        self.assertIn('btn-primary', buttons[0].get('class', '').split())
        self.assertEqual(buttons[0].get('icon'), 'fa-refresh')

    def test_filter(self):
        another = self.env.ref('base.user_admin') if self.env.uid == 1 else self.env.ref('base.user_root')
        self.cfg.user_ids = another
        run = self.execute_job()
        self.assertEqual(run.job_ids.skipped, 1)
        self.assertFalse(self.remote.ops)

    def test_retention(self):
        for _ in range(9):
            self.execute_job()
        self.assertEqual(self.run_model.search_count([('company_id', '=', self.env.company.id)]), 7)

    def test_missing_link_does_not_delete_by_vat(self):
        self.remote.rows[e.PARTNER].append(contact())
        self.p.unlink()
        self.execute_job('pending')
        self.assertFalse(self.remote.ops)
