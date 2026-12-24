"""Integration tests for a disposable database. Network access is mocked."""
from unittest.mock import patch
from lxml import etree
from odoo.tests import TransactionCase, tagged
from odoo.exceptions import UserError, ValidationError
from ..models.transfer import snapshot
from .test_catalog import Remote


@tagged('post_install', '-at_install')
class TestProductsSync(TransactionCase):
    def setUp(self):
        super().setUp()
        cfg_model = self.env['opos.config']
        self.cfg = cfg_model.search([('company_id','=',self.env.company.id)]) or cfg_model.create({})
        self.cfg.optima_excluded_domain = 'example.invalid'
        self.target = self.env['opos.target'].create({
            'name':'Demo', 'config_id':self.cfg.id, 'url':'https://example.invalid',
            'password':'test-key', 'login':'demo', 'db':'test', 'enabled':True,
            'gallery':False, 'vendors':False, 'images':False, 'web':False,
            'language':self.env.user.lang or 'en_US'})
        self.p = self.env['product.template'].create({'name':'Lámpara de prueba',
                                                       'default_code':'PRUEBA-001'})
        self.runner = self.env['opos.run']
        self.events = self.env['opos.event']
        self.remote = Remote()
        self.remote.currency = self.env.company.currency_id.name
        data = snapshot(self.p.with_context(active_test=False),self.target,self.env.company)
        self.remote.db['product.category'].clear()
        parent = False
        for part in data['category']:
            parent = self.remote.add('product.category', name=part, parent_id=parent)['id']
        unit = data['unit']
        self.remote.db['uom.uom'][0].update(name=unit['name'], factor=unit['factor'],
                                           **{'category_id.name':unit['category']})
        fields = self.remote.fields
        def meta(model):
            catalog = fields(model)
            if model == 'product.template':
                catalog.update({k:{'type':'char'} for k in data['values']})
            return catalog
        self.remote.fields = meta
        client = patch.object(type(self.target), '_client', return_value=self.remote)
        client.start()
        self.addCleanup(client.stop)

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
        target = self.env['opos.target'].create({
            'name': 'HTTP', 'config_id': self.cfg.id, 'url': 'http://192.0.2.20:8069/',
            'db': 'other', 'login': 'sync', 'enabled': False})
        self.assertEqual(target.url, 'http://192.0.2.20:8069')

    def test_daily_pending_schedule(self):
        from datetime import datetime
        from odoo import fields
        runner = self.env['opos.run'].sudo()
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
        runner = self.env['opos.run'].sudo()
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
        wizard = self.env['opos.wizard']
        self.assertEqual(list(dict(wizard.fields_get(['mode'])['mode']['selection'])),
                         ['single', 'pending'])
        self.assertEqual(wizard.default_get(['mode'])['mode'], 'single')
        self.assertNotIn('preview', wizard._fields)
        with self.assertRaises(UserError):
            self.runner._start(self.env.company.id, self.env.uid, self.target.ids, 'full')
        with self.assertRaises(UserError):
            self.runner._start(self.env.company.id, self.env.uid, self.target.ids, 'single')

    def test_retired_jobs_leave_pending_events_untouched(self):
        events = self.events.search([('target_id', '=', self.target.id)])
        self.assertTrue(events)
        for mode, preview in [('full', False), ('single', True), ('pending', True), ('optima', False)]:
            run = self.runner._start(self.env.company.id, self.env.uid, self.target.ids,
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
        run = self.runner._start(self.env.company.id, self.env.uid, self.target.ids,
                                   mode, pid=self.p.id if mode == 'single' else False)
        for _ in range(12):
            run.job_ids._batch()
            if run.job_ids.done:
                break
        self.assertTrue(run.job_ids.done)
        run._finish()
        return run

    def test_optima_domain_and_price_retention(self):
        from ..catalog import OPTIMA
        self.assertFalse(self.target._optima_enabled())
        self.cfg.optima_excluded_domain = 'b2b.optimaluz.com'
        self.target.vendors = True
        self.assertTrue(self.target._optima_enabled())
        self.remote.add('res.partner', id=780, active=True, name=OPTIMA, company_id=False)
        self.remote.db['res.currency'][0]['name'] = self.remote.currency
        self.execute_job()
        lines = self.remote.db['product.supplierinfo']
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0]['product_code'], 'PRUEBA-001')
        self.assertEqual(lines[0]['price'], 0)
        lines[0]['price'] = 23.00
        self.execute_job()
        self.assertEqual([line['price'] for line in self.remote.db['product.supplierinfo']], [23.00])

    def test_single_product_after_remote_deletion(self):
        from ..catalog import OPTIMA
        self.cfg.optima_excluded_domain = 'b2b.optimaluz.com'
        self.remote.add('res.partner', id=780, active=True, name=OPTIMA, company_id=False)
        self.remote.db['res.currency'][0]['name'] = self.remote.currency
        self.assertEqual(self.execute_job().job_ids.created, 1)
        links = self.env['opos.link']
        domain = [('target_id', '=', self.target.id), ('source_id', '=', self.p.id)]
        link = links.search(domain)
        self.assertEqual(link.remote_id, 100)
        for model in ('product.template', 'product.product', 'product.supplierinfo'):
            self.remote.db[model].clear()
            self.remote.add(model, id=90, product_tmpl_id=90, default_code='other')
        self.remote.ops.clear()
        self.assertEqual(self.execute_job().job_ids.created, 1)
        self.assertEqual(links.search(domain), link)
        self.assertEqual(link.remote_id, 101)
        self.assertEqual(link.children['optima']['ids'], [101])
        self.assertEqual(self.execute_job().job_ids.unchanged, 1)

    def test_shared_domain_is_evaluated_per_destination(self):
        other = self.env['opos.target'].create({
            'name': 'Otro', 'url': 'https://B2B.OPTIMALUZ.COM:8073/', 'db': 'other',
            'login': 'sync', 'config_id': self.cfg.id, 'enabled': False})
        self.assertFalse(self.target._optima_enabled())
        self.assertTrue(other._optima_enabled())
        self.cfg.optima_excluded_domain = 'b2b.optimaluz.com'
        self.assertTrue(self.target._optima_enabled())
        self.assertFalse(other._optima_enabled())
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            self.cfg.optima_excluded_domain = 'https://b2b.optimaluz.com/path'

    def test_vendor_match_settings(self):
        partner = self.env['res.partner'].create({'name': 'Proveedor de prueba'})
        match = self.env['opos.vendor.match']
        values = {'target_id': self.target.id, 'partner_id': partner.id, 'remote_id': 45}
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            match.create(values)
        partner.with_context(no_vat_validation=True).write({'vat': 'ES12345678Z'})
        self.target.write({'vendor_match_ids': [(0, 0, dict(partner_id=partner.id, remote_id=45))]})
        self.assertEqual(self.target.vendor_match_ids.partner_id, partner)
        self.assertEqual(self.target.vendor_match_ids.remote_id, 45)
        view = self.target.get_view(view_id=self.env.ref('products_multi_odoo_sync.view_opos_target').id,
                                    view_type='form')
        self.assertIn('vendor_match_ids', view['arch'])

    def test_product_view_dependencies(self):
        template = self.env['product.template']
        for field in ('product_brand_id', 'website_description', 'public_categ_ids',
                      'is_published', 'is_storable', 'invoice_policy', 'show_availability',
                      'available_threshold', 'out_of_stock_message', 'allow_out_of_stock_order'):
            self.assertIn(field, template._fields, field)
        self.assertIn('product.image', self.env)

    def test_brand_and_sync_views(self):
        field = self.env['product.template']._fields['product_brand_id']
        self.assertEqual(field.comodel_name, 'product.brand')
        for model, kind, xmlid, action in (
            ('product.template', 'form', 'product.product_template_only_form_view', 'action_opos_sync'),
            ('product.product', 'form', 'product.product_normal_form_view', 'action_opos_from_variant'),
            ('product.template', 'list', 'product.product_template_tree_view', 'action_opos_sync'),
        ):
            view = self.env[model].get_view(view_id=self.env.ref(xmlid).id, view_type=kind)
            root = etree.fromstring(view['arch'].encode())
            self.assertEqual(len(root.xpath('//button[@name=$method]', method=action)), 1, xmlid)
            if kind == 'form':
                buttons = root.xpath('/form/header/button[@name=$method]', method=action)
                self.assertEqual(len(buttons), 1, xmlid)
                self.assertIn('btn-primary', buttons[0].get('class', '').split())
                self.assertEqual(buttons[0].get('icon'), 'fa-refresh')

    def test_form_actions(self):
        self.assertEqual(self.p.action_opos_sync()['context']['default_template_id'],self.p.id)
        self.assertEqual(self.p.product_variant_id.action_opos_from_variant()['res_model'],'opos.wizard')

    def test_security(self):
        self.assertFalse(self.target.password)
        self.assertTrue(self.target.has_key)
        with self.assertRaises(ValidationError):
            self.env['opos.target'].create({'url':'http://example.invalid/web','config_id':self.cfg.id,
                                            'name':'test','login':'sync','db':'demo'})

    def test_pending_and_retention(self):
        self.p.product_variant_id.write({'default_code':'PRUEBA-002'})
        for _ in range(8):
            self.execute_job()
        self.p.product_variant_id.write({'default_code': 'PRUEBA-003'})
        self.assertEqual(self.runner.search_count([('company_id','=',self.env.company.id)]),7)
        self.assertTrue(self.events.search_count([('source_id','=',self.p.id)]))

    def test_author(self):
        self.cfg.user_ids = self.env.ref('base.user_root' if self.env.uid != 1 else 'base.user_admin')
        self.assertEqual(self.execute_job().job_ids.skipped,1)
        self.assertFalse(self.remote.ops)

    def test_remote_field_in_history(self):
        from xmlrpc.client import Fault
        original = self.remote.create
        def fail_template(model, vals):
            if model == 'product.template':
                raise Fault(1, 'ValueError: Wrong value for product.template.name: example-secret')
            return original(model, vals)
        with patch.object(self.remote, 'create', side_effect=fail_template):
            run = self.execute_job()
        line = run.line_ids.filtered(lambda l: l.result == 'error' and l.source_id == self.p.id)
        self.assertEqual(len(line), 1)
        self.assertIn('Alta · product.template', line.detail)
        self.assertIn('Campo indicado por Odoo: name', line.detail)
        self.assertNotIn('example-secret', line.detail)

    def test_product_and_delete(self):
        self.execute_job()
        self.assertEqual(len(self.remote.db['product.template']),1)
        self.p.list_price=100.50
        self.execute_job('pending')
        self.assertEqual(self.remote.db['product.template'][0]['list_price'],100.50)
        self.p.unlink()
        self.execute_job('pending')
        self.assertFalse(self.remote.db['product.template'])
