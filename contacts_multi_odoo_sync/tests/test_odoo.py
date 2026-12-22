"""Integration suite for an isolated Odoo database. No external service is contacted."""
from unittest.mock import patch
from lxml import etree
from odoo.tests import TransactionCase, tagged
from odoo.exceptions import ValidationError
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

    def execute_job(self, mode='single', preview=False):
        run = self.run_model._start(self.env.company.id, self.env.uid, self.target.ids,
                                    mode, preview, True, self.p.id)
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
        self.execute_job(preview=True)
        self.assertFalse(self.remote.ops)
        self.execute_job()
        self.assertIs(type(self.remote.rows[e.PARTNER][0]['comment']), str)
        self.p.comment = '<p>Modificación</p>'
        self.execute_job()
        self.assertIn('Modificación', self.remote.rows[e.PARTNER][0]['comment'])

    def test_preview_write_and_delete(self):
        self.execute_job(preview=True)
        self.assertFalse(self.remote.ops)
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
        self.assertEqual(self.execute_job(preview=True).job_ids.created, 1)
        self.assertEqual(link.remote_id, 100)
        self.assertFalse(self.remote.ops)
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
            self.execute_job(preview=True)
        self.assertEqual(self.run_model.search_count([('company_id', '=', self.env.company.id)]), 7)

    def test_missing_link_does_not_delete_by_vat(self):
        self.remote.rows[e.PARTNER].append(contact())
        self.p.unlink()
        self.execute_job('pending')
        self.assertFalse(self.remote.ops)
