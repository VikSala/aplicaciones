"""Offline smoke tests of Transfer with a simulated ORM and a simulated destination."""
import importlib.util
import sys
import types
from pathlib import Path
from unittest import TestCase, main

root = Path(__file__).resolve().parents[1]


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, root / file)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


if __name__ != '__main__':
    raise ImportError('Run directly with Python, outside Odoo.')

sys.modules['demo'] = types.ModuleType('demo')
sys.modules['demo.models'] = types.ModuleType('demo.models')
sys.modules['demo.tests'] = types.ModuleType('demo.tests')
sys.modules['odoo.exceptions'] = types.SimpleNamespace(AccessError=PermissionError)
e = load('demo.engine', 'engine.py')
transfer = load('demo.models.transfer', 'models/transfer.py')
fake = load('demo.tests.test_engine', 'tests/test_engine.py')
NS = types.SimpleNamespace


class Local:
    parent_id = False
    category_id = []
    id = 14

    def __init__(self):
        self._fields = dict.fromkeys(transfer.BASIC, False)
        self._fields.update(type='contact', name='Ejemplo', phone='111', active=True,
                            vat='ES123', email='a@example.invalid', is_company=True)

    def __getitem__(self, key):
        return self._fields[key]


class Link(NS):
    def write(self, vals):
        vars(self).update(vals)
        return True


class Links:
    def __init__(self):
        self.row = None

    def create(self, vals):
        self.row = Link(**vals, banks={}, unlink=lambda: setattr(self, 'row', None))
        return self.row

    def search(self, filters, limit=1):
        return self.row

    def search_count(self, filters):
        return int(self.row is not None)


class Destination(fake.Fake):
    def fields(self, model):
        if model == e.BANK:
            return super().fields(model)
        return dict.fromkeys(list(transfer.BASIC) + e.IDENTITY + ['category_id'], {})

    def create(self, model, vals):
        if model == e.PARTNER:
            vals = dict(fake.contact(100 + len(self.rows[model]), category_id=[]), **vals)
        return super().create(model, vals)


class Lifecycle(TestCase):
    def setUp(self):
        self.p = Local()
        self.remote = Destination()
        self.links = Links()
        self.job = NS(target_id=NS(id=88, _client=lambda: self.remote, legacy=True, banks=False,
                                   images=False, trade_field=False),
                      run_id=NS(company_id=1, preview=False, mode='single', automatic=False),
                      env={'ocos.link': self.links, 'ir.config_parameter': NS(get_param=lambda name: 'DB')})
        self.s = transfer.Transfer(self.job, self.p)

    def _fiscal(self, rows, local=('es_ES', 'en_US'), remote=('es_ES', 'en_US')):
        from unittest.mock import Mock
        key = 'property_account_position_id'
        self.s.meta[key] = {}
        def search_lang(domain, limit):
            self.assertEqual(domain, [('active', '=', True), ('code', '=', 'es_ES')])
            self.assertEqual(limit, 1)
            return 'es_ES' in local
        rec = NS(id=47, name='Domestic', env={'res.lang': NS(search=search_lang)})
        names = {'es_ES': 'Nacional', 'en_US': 'Domestic'}
        rec.with_context = Mock(side_effect=lambda lang: NS(name=names[lang]))
        self.p._fields[key] = rec
        self.remote.rows['res.lang'] = [dict(code=lang, active=True) for lang in remote]
        original = self.remote.fields
        self.remote.fields = lambda m: (dict(name={}, active={}, company_id={})
                                        if m == 'account.fiscal.position' else original(m))

        def find(lang, model, domain, fields, limit):
            self.assertEqual(model, 'account.fiscal.position')
            self.assertEqual(lang, 'es_ES')
            self.assertEqual(fields, ['id', 'name'] if domain[2][2] else ['id'])
            self.assertEqual(domain[0], ('name', '=', names[lang]))
            self.assertEqual(domain[1], ('company_id', 'in', [False, 1]))
            self.assertEqual(domain[2][:2], ('active', '='))
            return [dict(id=rid, name=values[lang]) for rid, company, active, values in rows
                    if company in domain[1][2] and active == domain[2][2]
                    and values.get(lang) == names[lang]][:limit]
        original_find = self.remote.find
        self.remote.with_language = Mock(return_value=self.remote)
        self.s.client = e.name_client(self.remote, rec.env)
        lang = self.remote.with_language.call_args[0][0]
        self.remote.find = lambda model, *args, **kw: (
            find(lang, model, *args, **kw) if model == 'account.fiscal.position'
            else original_find(model, *args, **kw))
        return key

    def test_fiscal_other_user_language_and_company(self):
        key = self._fiscal([(47, 2, True, {'es_ES': 'Nacional'}),
                            (15, 1, True, {'es_ES': 'Nacional', 'en_US': 'National'})])
        self.assertEqual(self.s.send(self.p)[0], 'create')
        self.assertEqual(self.remote.rows[e.PARTNER][0][key], 15)
        self.assertEqual(self.s.send(self.p)[0], 'same')
        self.remote.with_language.assert_called_once_with('es_ES')
        self.p._fields[key].with_context.assert_called_once_with(lang='es_ES')

    def test_same_fiscal_id_in_two_languages(self):
        key = self._fiscal([(782, False, True, {'es_ES': 'Nacional', 'en_US': 'Domestic'})])
        self.assertEqual(self.s.send(self.p)[0], 'create')
        self.assertEqual(self.remote.rows[e.PARTNER][0][key], 782)

    def test_fiscal_missing_then_retry_existing_partner(self):
        rows = []
        key = self._fiscal(rows)
        status, detail = self.s.send(self.p)
        self.assertEqual(status, 'error')
        self.assertIn('Contacto creado en destino (ID 100)', detail)
        self.assertIn('Posición fiscal', detail)
        self.assertIn('No hay coincidencia activa', detail)
        self.assertNotIn(key, self.remote.ops[0][1])
        self.assertEqual(self.links.row.remote_id, 100)
        self.remote.rows[e.PARTNER][0][key] = False
        rows.append((95, 1, True, {'es_ES': 'Nacional'}))
        self.assertEqual(self.s.send(self.p)[0], 'update')
        self.assertEqual(self.remote.ops[-1], ('write', 100, {key: 95}))
        self.assertEqual(self.s.send(self.p)[0], 'same')
        self.assertEqual(len(self.remote.rows[e.PARTNER]), 1)

    def test_fiscal_archived_preserves_existing_destination_value(self):
        self.s.send(self.p)
        key = self._fiscal([(1, 1, False, {'es_ES': 'Nacional'})])
        self.remote.rows[e.PARTNER][0][key] = [99, 'Destino']
        self.remote.ops.clear()
        status, detail = self.s.send(self.p)
        self.assertEqual(status, 'error')
        self.assertIn('archivada', detail)
        self.assertFalse(self.remote.ops)
        self.assertEqual(self.remote.rows[e.PARTNER][0][key][0], 99)

    def test_only_spanish_wins_when_english_points_to_another_id(self):
        key = self._fiscal([(1, 1, True, {'es_ES': 'Nacional', 'en_US': 'National'}),
                            (2, 1, True, {'es_ES': 'Otra', 'en_US': 'Domestic'})])
        self.assertEqual(self.s.send(self.p)[0], 'create')
        self.assertEqual(self.remote.rows[e.PARTNER][0][key], 1)
        self.remote.with_language.assert_called_once_with('es_ES')

    def test_english_only_match_does_not_change_fiscal_position(self):
        self.s.send(self.p)
        key = self._fiscal([(2, 1, True, {'es_ES': 'Otra', 'en_US': 'Domestic'})])
        self.remote.rows[e.PARTNER][0][key] = [99, 'Posición previa']
        self.remote.ops.clear()
        status, detail = self.s.send(self.p)
        self.assertEqual(status, 'error')
        self.assertIn('nombre en español', detail)
        self.assertFalse(self.remote.ops)
        self.assertEqual(self.remote.rows[e.PARTNER][0][key][0], 99)

    def test_fiscal_rejects_mismatched_label_returned_by_destination(self):
        from unittest.mock import Mock
        key = self._fiscal([])
        original_find = self.remote.find
        self.remote.find = lambda model, *args, **kw: (
            [dict(id=1, name='Domestic')] if model == 'account.fiscal.position'
            else original_find(model, *args, **kw))
        status, detail = self.s.send(self.p)
        self.assertEqual(status, 'error')
        self.assertIn('No coincide el nombre en español', detail)
        self.assertNotIn(key, self.remote.ops[0][1])

    def test_fiscal_two_exact_names_in_same_language(self):
        key = self._fiscal([(i, 1, True, {'es_ES': 'Nacional'}) for i in [31, 32]])
        status, detail = self.s.send(self.p)
        self.assertEqual(status, 'error')
        self.assertIn('varias coincidencias', detail)
        self.assertNotIn(key, self.remote.ops[0][1])

    def test_fiscal_spanish_inactive_at_source(self):
        with self.assertRaisesRegex(e.Issue, 'es_ES.*en origen'):
            self._fiscal([], local=('en_US',), remote=('es_ES',))
        self.assertFalse(self.remote.ops)
        self.remote.with_language.assert_not_called()

    def test_fiscal_spanish_inactive_at_destination(self):
        with self.assertRaisesRegex(e.Issue, 'es_ES.*en destino'):
            self._fiscal([(42, 1, True, {'en_US': 'Domestic'})], remote=('en_US',))
        self.assertFalse(self.remote.ops)
        self.remote.with_language.assert_not_called()

    def test_payment_terms_price_list_and_parent_tags_in_spanish(self):
        self.remote.fields = lambda model: {'name': {}, 'active': {}}
        keys = ('property_payment_term_id', 'property_supplier_payment_term_id',
                'property_product_pricelist')
        self.p._fields.update(dict(zip(keys, [NS(name='Al contado'), NS(name='30 días'),
                                              NS(name='General', currency_id=NS(name='EUR'))])))
        self.s.meta.update(dict.fromkeys(keys, {}))
        self.remote.rows['account.payment.term'] = [
            dict(id=19, name='Immediate Payment', active=True),
            dict(id=22, name='Al contado', active=True), dict(id=29, name='30 días', active=True)]
        self.remote.rows['product.pricelist'] = [
            {'id': 42, 'name': 'General', 'currency_id.name': 'EUR', 'active': True},
            {'id': 43, 'name': 'General', 'currency_id.name': 'USD', 'active': True}]
        self.p.category_id = [NS(name='Iluminación', parent_id=NS(name='Clientes'))]
        self.remote.rows['res.partner.category'] = [
            {'id': 89, 'name': 'Iluminación', 'parent_id.name': 'Clientes'},
            {'id': 90, 'name': 'Iluminación', 'parent_id.name': 'Otros'}]
        warnings, changes = [], {}
        vals = self.s.values(self.p, False, warnings)
        self.s.tags(self.p, {}, changes)
        self.assertEqual(warnings, [])
        self.assertEqual([vals[key] for key in keys], [22, 29, 42])
        self.assertEqual(changes['category_id'], [[6, 0, [89]]])

    def test_fiscal_spanish_only_and_contact_language_preserved(self):
        self.p._fields['lang'] = 'en_US'
        key = self._fiscal([(7, 1, True, {'es_ES': 'Nacional'})],
                           local=('es_ES',), remote=('es_ES',))
        self.assertEqual(self.s.send(self.p)[0], 'create')
        self.assertEqual(self.remote.rows[e.PARTNER][0][key], 7)
        self.assertEqual(self.remote.rows[e.PARTNER][0]['lang'], 'en_US')

    def test_fiscal_local_read_denied(self):
        from unittest.mock import Mock
        key = self._fiscal([])
        self.p._fields[key].with_context = Mock(side_effect=PermissionError('private'))
        status, detail = self.s.send(self.p)
        self.assertEqual(status, 'error')
        self.assertIn('permisos de lectura del usuario de origen', detail)
        self.assertNotIn('private', detail)
        self.assertNotIn(key, self.remote.ops[0][1])

    def test_html_preview_creation_and_update(self):
        try:
            from markupsafe import Markup
        except ImportError:
            class Markup(str):
                pass
        self.p._fields['comment'] = Markup('<p>Información &amp; luz</p>')
        self.s.preview = True
        self.assertEqual(self.s.send(self.p)[0], 'create')
        self.assertFalse(self.remote.ops)
        self.s.preview = False
        self.assertEqual(self.s.send(self.p)[0], 'create')
        row = self.remote.rows[e.PARTNER][0]
        self.assertIs(type(row['comment']), str)
        self.assertEqual(row['comment'], '<p>Información &amp; luz</p>')
        self.p._fields['comment'] = Markup('<p>Renovación</p>')
        self.assertEqual(self.s.send(self.p)[0], 'update')
        self.assertIs(type(row['comment']), str)
        self.assertEqual(row['comment'], '<p>Renovación</p>')
        self.assertEqual(self.s.send(self.p)[0], 'same')

    def test_invalid_comment_identifies_field_without_write(self):
        self.p._fields['comment'] = object()
        for preview in (True, False):
            self.s.preview = preview
            with self.assertRaisesRegex(e.Issue, 'Alta.*res.partner.*comment.*TypeError'):
                self.s.send(self.p)
            self.assertFalse(self.remote.ops)

    def test_bad_image_source_identifies_field(self):
        self.s.target.images = True
        self.s.meta['image_1920'] = {}
        self.p._fields['image_1920'] = bytes([255])
        with self.assertRaisesRegex(e.Issue, 'origen.*res.partner.*image_1920'):
            self.s.send(self.p)
        self.assertFalse(self.remote.ops)

    def test_remote_fault_no_contact_values(self):
        from unittest.mock import patch
        from xmlrpc.client import Fault
        with patch.object(self.remote,'create',side_effect=Fault(1,
                'ValueError: Wrong value for res.partner.comment: private')) as call:
            with self.assertRaises(e.Issue) as caught:
                self.s.send(self.p)
        self.assertEqual(call.call_count, 1)
        message = str(caught.exception)
        self.assertIn('Campo indicado por Odoo: comment', message)
        self.assertNotIn('private', message)
        self.assertNotIn('a@example.invalid', message)

    def test_unknown_update_reports_request_fields(self):
        from unittest.mock import patch
        self.s.send(self.p)
        self.p._fields.update(phone='123', comment='private')
        with patch.object(self.remote, 'write', side_effect=TypeError('private')):
            with self.assertRaises(e.Issue) as caught:
                self.s.send(self.p)
        message = str(caught.exception)
        for part in ('Actualización', 'res.partner', 'Campo sin identificar', 'comment', 'phone'):
            self.assertIn(part, message)
        self.assertNotIn('private', message)

    def deleted_contact(self):
        self.p.id = 3804
        self.assertEqual(self.s.send(self.p)[0], 'create')
        self.assertEqual(self.links.row.remote_id, 100)
        self.remote.rows[e.PARTNER].clear()
        # Leave an unrelated contact so that the next simulated ID is different.
        self.remote.rows[e.PARTNER].append(fake.contact(77, name='Otra', vat='ES77', email=False))
        self.links.row.banks = {'old': {'id': 87, 'stamp': 'old'}}
        self.links.row.stamp = '2026-01-01'
        self.remote.ops.clear()
        return self.links.row

    def test_3804_recreate_preview_and_repeat(self):
        saved = self.deleted_contact()
        self.s.preview = True
        status, message = self.s.send(self.p)
        self.assertEqual(status, 'create')
        self.assertIn('anterior ID 100', message)
        self.assertFalse(self.remote.ops)
        self.assertEqual(saved.remote_id, 100)
        self.assertIn('old', saved.banks)
        self.s.preview = False
        status, message = self.s.send(self.p)
        self.assertEqual(status, 'create', message)
        self.assertIn('Nuevo vínculo con el contacto ID 101', message)
        self.assertIs(saved, self.links.row)
        self.assertEqual((saved.source_id, saved.target_id, saved.remote_id), (3804, 88, 101))
        self.assertEqual(saved.banks, {})
        new = self.remote.rows[e.PARTNER][-1]
        self.assertEqual(new['ref'], 'SYNC_DB_3804')
        self.assertEqual(saved.stamp, new['create_date'])
        self.remote.ops.clear()
        self.assertEqual(self.s.send(self.p)[0], 'same')
        self.assertFalse(self.remote.ops)
        self.p._fields['phone'] = '222'
        self.assertEqual(self.s.send(self.p)[0], 'update')
        self.assertEqual(new['phone'], '222')
        self.assertEqual(len(self.remote.rows[e.PARTNER]), 2)

    def test_recreate_accounts_only_for_new_id(self):
        saved = self.deleted_contact()
        self.s.target.banks = True
        accounts = NS(ids=[8], mapped=lambda key: ['TEST-0001'])
        bank = NS(search=lambda domain: accounts)
        bank.sudo = lambda: bank
        self.p.env = {e.BANK: NS(with_context=lambda **kw: bank)}
        self.s.preview = True
        self.assertIn('alta bancaria', self.s.send(self.p)[1])
        self.assertIn('old', saved.banks)
        self.assertFalse(self.remote.ops)
        self.s.preview = False
        self.assertEqual(self.s.send(self.p)[0], 'create')
        self.assertEqual(list(saved.banks), [e.fingerprint('TEST-0001')])
        self.assertEqual(self.remote.rows[e.BANK][0]['partner_id'], 101)
        self.assertEqual(self.s.send(self.p)[0], 'same')
        self.assertEqual(len(self.remote.rows[e.BANK]), 1)

    def test_no_bulk_or_automatic_recreation(self):
        saved = self.deleted_contact()
        for mode, auto in [('pending', True), ('full', False), ('pending', False), ('single', True)]:
            self.job.run_id.mode, self.job.run_id.automatic = mode, auto
            svc = transfer.Transfer(self.job, self.p)
            with self.assertRaisesRegex(e.Issue, 'Solo el contacto abierto'):
                svc.send(self.p)
        with self.assertRaises(e.Issue):
            self.s.delete(self.p.id)
        self.assertEqual(saved.remote_id, 100)
        self.assertFalse(self.remote.ops)

    def test_existing_match_after_deletion_is_not_adopted(self):
        saved = self.deleted_contact()
        for candidate in (fake.contact(88, active=False), fake.contact(88, name='Otro', email=False),
                          fake.contact(88, vat=False), fake.contact(88, ref='SYNC_DB_3804'),
                          fake.contact(88, ref='ORIGEN_3804'), fake.contact(88, name='Otra', vat='ES88')):
            self.remote.rows[e.PARTNER] = [candidate]
            with self.assertRaises(e.Issue):
                self.s.send(self.p)
        self.assertFalse(self.remote.ops)
        self.assertEqual(saved.remote_id, 100)
        self.assertIn('old', saved.banks)

    def test_no_recreation_on_denied_or_inconsistent_read(self):
        from unittest.mock import patch
        saved = self.deleted_contact()
        for failure in (e.rpc.Fault(2, 'AccessError: secret'), TimeoutError()):
            self.remote.failure = failure
            with self.assertRaisesRegex(e.Issue, 'ID 100') as caught:
                self.s.send(self.p)
            self.assertNotIn('secret', str(caught.exception))
        self.remote.failure = None
        for result in (None, False, [{'id': 100}]):
            with patch.object(self.remote, 'call', return_value=result), self.assertRaises(e.Issue):
                self.s.send(self.p)
        self.assertFalse(self.remote.ops)
        self.assertEqual(saved.remote_id, 100)

    def test_no_recreation_if_stamp_changed_or_protected(self):
        saved = self.deleted_contact()
        for changed in ({'create_date': 'new'}, {'user_ids': [45]}, {'company_id': 9}):
            candidate = fake.contact(100, create_date=saved.stamp)
            candidate.update(changed)
            self.remote.rows[e.PARTNER] = [candidate]
            with self.assertRaises(e.Issue):
                self.s.send(self.p)
        self.assertFalse(self.remote.ops)

    def test_failed_or_unconfirmed_creation_keeps_old_link(self):
        from unittest.mock import patch
        saved = self.deleted_contact()
        with patch.object(self.remote, 'create', side_effect=TimeoutError()), self.assertRaises(e.Issue):
            self.s.send(self.p)
        self.assertEqual(saved.remote_id, 100)
        with patch.object(self.remote, 'one', return_value=None), self.assertRaisesRegex(e.Issue, 'ID 101'):
            self.s.send(self.p)
        self.assertIn('old', saved.banks)
        self.assertEqual(saved.remote_id, 100)
        self.remote.ops.clear()
        with self.assertRaisesRegex(e.Issue, 'ID 101'):
            self.s.send(self.p)
        self.assertFalse(self.remote.ops)

    def test_missing_parent_does_not_create_child(self):
        self.deleted_contact()
        self.p.parent_id = NS(id=3804)
        self.p.id = 3805
        with self.assertRaisesRegex(e.Issue, 'empresa matriz'):
            self.s.send(self.p)
        self.assertFalse(self.remote.ops)

    def test_roundtrip(self):
        self.assertEqual(self.s.send(self.p)[0], 'create')
        self.assertEqual(self.links.row.remote_id, 100)
        self.assertEqual(self.s.send(self.p)[0], 'same')
        self.remote.rows[e.PARTNER][0]['phone'] = 'edited elsewhere'
        self.assertEqual(self.s.send(self.p)[0], 'update')
        self.assertEqual(self.remote.rows[e.PARTNER][0]['phone'], '111')
        self.p._fields.update(phone=False, active=False)
        self.assertEqual(self.s.send(self.p)[0], 'update')
        self.assertFalse(self.remote.rows[e.PARTNER][0]['active'])
        self.assertEqual(self.s.delete(14)[0], 'delete')
        self.assertFalse(self.links.row)
        self.assertFalse(self.remote.rows[e.PARTNER])

    def test_name_only_preserves_existing_vat(self):
        self.s.send(self.p)
        self.links.row = None
        dest = self.remote.rows[e.PARTNER][0]
        dest.update(ref=False, vat='ES999', email=False)
        self.p._fields.update(vat=False, email=False, phone='222')
        self.assertEqual(self.s.send(self.p)[0], 'update')
        self.assertEqual(self.s.send(self.p)[0], 'same')
        self.assertEqual(dest['vat'], 'ES999')
        self.assertEqual(dest['phone'], '222')
        self.assertEqual(len(self.remote.rows[e.PARTNER]), 1)

    def test_preview(self):
        self.s.preview = True
        self.assertEqual(self.s.send(self.p)[0], 'create')
        self.assertFalse(self.links.row)
        self.assertFalse(self.remote.ops)

    def test_replay_without_link(self):
        self.s.send(self.p)
        self.links.row = None
        self.assertEqual(self.s.send(self.p)[0], 'same')
        self.assertEqual(len(self.remote.rows[e.PARTNER]), 1)

    def test_no_link(self):
        self.s.send(self.p)
        self.links.row = None
        self.assertEqual(self.s.delete(14)[0], 'skip')
        self.assertEqual(len(self.remote.rows[e.PARTNER]), 1)

    def test_protected(self):
        self.s.send(self.p)
        self.remote.rows[e.PARTNER][0]['user_ids'] = [87]
        with self.assertRaises(e.Issue):
            self.s.delete(14)

    def test_old_ref(self):
        self.s.send(self.p)
        self.links.row = None
        self.remote.rows[e.PARTNER][0]['ref'] = 'ORIGEN_14'
        self.p._fields['name'] = 'Nombre nuevo'
        self.assertEqual(self.s.send(self.p)[0], 'update')
        self.assertEqual(self.remote.rows[e.PARTNER][0]['ref'], 'ORIGEN_14')


main(verbosity=2)
