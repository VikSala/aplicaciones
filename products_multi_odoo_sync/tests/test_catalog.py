"""Portable functional tests with a simulated Odoo XML-RPC endpoint."""
import sys
import unittest
from unittest.mock import patch
from collections import defaultdict
from copy import deepcopy
from types import SimpleNamespace as NS, ModuleType
from pathlib import Path
from xmlrpc.client import Fault
if __package__:
    from .. import engine as e
    from ..catalog import Catalog, OPTIMA, optima_enabled, DEFAULT_OPTIMA_EXCLUDED_DOMAIN
else:
    package = ModuleType('sync_demo')
    package.__path__ = [str(Path(__file__).resolve().parents[1])]
    sys.modules[package.__name__] = package
    from sync_demo import engine as e
    from sync_demo.catalog import Catalog, OPTIMA, optima_enabled, DEFAULT_OPTIMA_EXCLUDED_DOMAIN


class Link(NS):
    def write(self, vals):
        vars(self).update(vals)
        return True


class Links:
    def __init__(self):
        self.row = None

    def search_count(self, domain):
        return int(self.row is not None)

    def create(self, vals):
        self.row = Link(**vals, codes=[], children={})
        return self.row


class Remote:
    currency = 'EUR'
    company = 4

    def __init__(self):
        self.db = defaultdict(list)
        self.ops = []
        self.failure = None
        self.add('product.category', id=12, name='Raíz', parent_id=False)
        self.add('product.category', id=13, name='Luz', parent_id=12)
        self.add('uom.uom', id=6, name='Ud', active=True, factor=1.0, **{'category_id.name':'Ud'})
        self.add('res.currency', id=21, name='EUR', active=True)
        self.add('res.partner', id=44, name='Fábrica', active=True, vat='ES123',
                 company_id=False, parent_id=False)

    def with_language(self, code):
        # The single-language Odoo fixture shares the same records for every locale.
        return self

    def add(self, model, **vals):
        row = dict(id=len(self.db[model])+100, create_date='2026-01-02 12:00:00')
        row.update(vals)
        self.db[model].append(row)
        return row

    def fields(self, model):
        names = {
            e.TEMPLATE: 'name active type description out_of_stock_message image_1920 x_icono1 x_almacen_local x_url is_storable is_published show_availability available_threshold',
            e.VARIANT: 'active default_code barcode standard_price image_variant_1920',
            e.IMAGE: 'product_tmpl_id product_variant_id name sequence image_1920 video_url',
            e.SELLER: 'product_tmpl_id product_id company_id partner_id currency_id price product_name product_code min_qty delay discount sequence date_start date_end',
        }
        meta = {k:{'type':'char'} for k in names[model].split()}
        if model == e.TEMPLATE:
            meta['product_brand_id'] = dict(type='many2one', relation='product.brand')
            meta['product_tag_ids'] = dict(type='many2many', relation='product.tag')
            meta['public_categ_ids'] = dict(type='many2many', relation='product.public.category')
        return meta

    def find(self, model, domain, fields, limit=2):
        def match(row):
            for key, op, value in domain:
                actual = row.get(key, False)
                if op == '=' and actual != value:
                    return False
                if op == 'in' and actual not in value:
                    return False
                if op == '=ilike':
                    literal = ''.join(c for c in value if c != chr(92))
                    if (actual or '').casefold() != literal.casefold():
                        return False
                if op not in ('=', 'in', '=ilike'):
                    raise AssertionError(op)
            return True
        return [{k:deepcopy(r.get(k,False)) for k in fields+['id']}
                for r in self.db[model] if match(r)][:limit or None]

    def one(self, model, rid, fields):
        return next(iter(self.find(model, [('id','=',rid)], fields)), None)

    def _values(self, vals):
        return {k: v[0][2] if isinstance(v, list) and v and v[0][0] == 6 else v for k,v in vals.items()}

    def create(self, model, vals):
        self.ops.append(('create', model, deepcopy(vals)))
        vals = self._values(vals)
        commands = vals.pop('attribute_line_ids', [])
        row = self.add(model, **vals)
        if model == e.TEMPLATE:
            combinations = [[]]
            for _, _, line in commands:
                line = self._values(line)
                self.add(e.LINE, active=True, product_tmpl_id=row['id'], **line)
                attr = self.one('product.attribute', line['attribute_id'], ['create_variant'])
                opts = []
                for value in line['value_ids']:
                    opts.append(self.add(e.PTAV, product_tmpl_id=row['id'], ptav_active=True,
                        price_extra=0.0, product_attribute_value_id=value)['id'])
                if attr['create_variant'] == 'always':
                    combinations = [a+[b] for a in combinations for b in opts]
            for comb in reversed(combinations):
                self.add(e.VARIANT, product_tmpl_id=row['id'], default_code=vals.get('default_code', False),
                         active=vals['active'], barcode=False, standard_price=0.0,
                         product_template_attribute_value_ids=comb)
        return row['id']

    def write(self, model, rid, vals):
        if vals:
            self.ops.append(('write', model, deepcopy(vals)))
            next(r for r in self.db[model] if r['id']==rid).update(self._values(vals))

    def call(self, model, method, args):
        if method == 'read':
            assert args[1] == ['create_date']
            return self.find(model, [('id', 'in', args[0])], args[1], 0)
        self.ops.append((method,model,args))
        assert method == 'unlink'
        if self.failure:
            raise self.failure
        self.db[model] = [r for r in self.db[model] if r['id'] not in args[0]]
        return True


def product():
    unit = dict(name='Ud', category='Ud', factor=1.0)
    return dict(name='Foco', shared=True, currency='EUR', price=42.57, type='consu',
        category=['Raíz','Luz'], unit=unit, purchase_unit=unit, relations={}, groups={},
        attributes=[], warnings=[], vendors=[], gallery=[],
        values=dict(name='Foco', active=True, description='Cálido', is_storable=True,
                    x_almacen_local='A1', x_url='https://example.invalid', x_icono1='eA=='),
        variants=[dict(local_id=7, default_code='001', combination=[], barcode=False, active=True,
                       standard_price=11.25)])


def seller():
    return dict(local_id='18', supplier=29, name='Fábrica', vat='ES123', currency='EUR',
                variant=False, specific=True, vals=dict(price=9.11, min_qty=3.0, product_code='F01',
                product_name='Foco', date_start=False, date_end=False, delay=1, discount=0.0, sequence=2))


def multiple(d):
    d['attributes'] = [dict(name='Color', mode='always', display='select',
                            values=[('Blanco', 2.0), ('Negro', 3.0)])]
    d['variants'] = [dict(local_id=i, default_code=sku, combination=[('Color', name)],
                          active=True, standard_price=float(i), barcode=False)
                     for i, sku, name in [(7,'001','Blanco'), (8,'002','Negro')]]


class Tests(unittest.TestCase):
    def setUp(self):
        self.c, self.links, self.d = Remote(), Links(), product()
        self.t = NS(id=5, web=True, legacy_stock=False, price_mode='source', costs=True,
                    clean_lines=False, excluded_ids=NS(ids=[]), vendors=True, vendor_match_ids=[])
        self.s = Catalog(self.c, self.t, False, self.links)

    def send(self):
        return self.s.send(19, self.d, self.links.row)[0]

    def use_optima(self, preview=False, active=True):
        self.c.add('res.partner', id=64, name=OPTIMA, active=active, company_id=False, vat='ES789')
        self.s = Catalog(self.c, self.t, preview, self.links, seed_optima=True)

    def optima_item(self, minimum=1, price=19):
        item = dict(seller(), supplier=62, name=OPTIMA, vat='ES789')
        item['vals'].update(min_qty=minimum, price=price)
        return item

    def test_spanish_template_duplicate_guard_with_english_text(self):
        self.d.update(name='Spotlight', lookup_name='Foco')
        self.d['values']['name'] = 'Spotlight'
        self.c.add(e.TEMPLATE, id=38, name='Foco')
        self.c.add(e.VARIANT, product_tmpl_id=38, default_code=False)
        with self.assertRaisesRegex(e.Issue, 'mismo nombre'):
            self.send()
        self.assertFalse(self.c.ops)

    def test_spanish_relations_and_english_content_remain_separate(self):
        from unittest.mock import Mock
        content = Mock(wraps=self.c)
        self.s = Catalog(self.c, self.t, False, self.links, content_client=content)
        self.d.update(name='Spotlight', lookup_name='Foco', vendors=[seller()])
        self.d['values'].update(name='Spotlight', description='Warm')
        self.d['groups']['product_tag_ids'] = [['Interior']]
        self.d['relations']['product_brand_id'] = ('product.brand', 'Luz')
        self.assertEqual(self.send(), 'create')
        self.assertEqual(self.c.db[e.TEMPLATE][0]['name'], 'Spotlight')
        self.assertEqual(self.c.db['product.tag'][0]['name'], 'Interior')
        self.assertEqual(self.c.db['product.brand'][0]['name'], 'Luz')
        self.assertEqual(self.send(), 'same')
        self.d['values']['description'] = 'Neutral'
        self.assertEqual(self.send(), 'update')
        self.assertEqual([c[0][0] for c in content.create.call_args_list], [e.TEMPLATE, e.SELLER])
        self.assertEqual(content.write.call_args[0][0], e.TEMPLATE)
        self.assertTrue(all(c[0][0] == e.SELLER for c in content.find.call_args_list))
        self.assertTrue(any(c[0][0] == e.TEMPLATE for c in content.one.call_args_list))

    def test_optima_exact_destination_host(self):
        domain = DEFAULT_OPTIMA_EXCLUDED_DOMAIN
        self.assertEqual(domain, 'b2b.optimaluz.com')
        for url in ('https://b2b.optimaluz.com/', 'https://B2B.OPTIMALUZ.COM:443',
                    'https://b2b.optimaluz.com.:8070/'):
            self.assertFalse(optima_enabled(url, domain))
        for url in ('https://alm.example.org', 'https://ose.example.org', 'https://optimaluz.com/',
                    'https://sub.b2b.optimaluz.com', 'https://b2b.optimaluz.com.example.org',
                    'http://localhost:8070', 'http://127.0.0.1:8073', 'http://[::1]:8069'):
            self.assertTrue(optima_enabled(url, domain))

    def test_optima_configurable_domain(self):
        self.assertFalse(optima_enabled('https://new.example.org', ' https://NEW.example.org:8069/ '))
        self.assertFalse(optima_enabled('https://new.example.org:443', 'new.example.org'))
        self.assertTrue(optima_enabled('https://b2b.optimaluz.com', 'new.example.org'))
        self.assertFalse(optima_enabled('http://[::1]:8070', '[::1]'))

    def test_optima_invalid_settings(self):
        for value in (False, '', '  ', 'https://', 'in valid', 'b2b.example.org/path',
                      'https://user:pass@host', '*.example.org', 'a..b', 'host:65536', 'site?x'):
            with self.subTest(value=value), self.assertRaises(e.Issue):
                optima_enabled('https://alm.example.org', value)

    def test_optima_excluded_destination_still_copies_suppliers(self):
        self.d['vendors'] = [seller()]
        self.s = Catalog(self.c, self.t, False, self.links, seed_optima=optima_enabled(
            'https://b2b.optimaluz.com:443/', DEFAULT_OPTIMA_EXCLUDED_DOMAIN))
        self.assertEqual(self.send(), 'create')
        self.assertEqual([r['partner_id'] for r in self.c.db[e.SELLER]], [44])
        self.use_optima()
        self.assertEqual(self.send(), 'same')
        self.assertEqual([r['partner_id'] for r in self.c.db[e.SELLER]], [44])

    def test_optima_other_destination_adds_once_and_protects_price_after_domain_change(self):
        self.c.add('res.partner', id=64, name=OPTIMA, active=True, company_id=False, vat='ES789')
        self.d['vendors'] = [seller()]
        url = 'https://alm.example.org'
        self.s = Catalog(self.c, self.t, False, self.links,
                         seed_optima=optima_enabled(url, DEFAULT_OPTIMA_EXCLUDED_DOMAIN))
        self.assertEqual(self.send(), 'create')
        rows = self.c.db[e.SELLER]
        self.assertEqual([r['partner_id'] for r in rows], [44, 64])
        rows[1]['price'] = 37
        self.s = Catalog(self.c, self.t, False, self.links,
                         seed_optima=optima_enabled(url, 'alm.example.org'))
        self.d['vendors'].append(dict(self.optima_item(), local_id='19'))
        self.send()
        self.assertEqual([(r['partner_id'], r['price']) for r in self.c.db[e.SELLER]],
                         [(44, 9.11), (64, 37)])

    def test_optima_initial_copy_and_local_price(self):
        self.use_optima()
        self.t.clean_lines = True
        self.d['vendors'] = [seller()]
        self.assertEqual(self.send(), 'create')
        rows = self.c.db[e.SELLER]
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]['partner_id'], 44)
        self.assertEqual(rows[0]['price'], 9.11)
        row = rows[1]
        self.assertEqual((row['partner_id'],row['product_name'],row['product_code'],
                          row['min_qty'],row['price']), (64, 'Foco', '001', 1, 0))
        self.assertEqual((row['company_id'], row['product_tmpl_id'], row['currency_id']), (4, 100, 21))
        row['price'] = 35.40
        self.d['vendors'][0]['vals']['price'] = 22
        self.assertEqual(self.send(), 'update')
        self.assertEqual(rows[0]['price'], 22)
        self.d['vendors'] = []
        self.assertEqual(self.send(), 'update')
        self.assertEqual(self.c.db[e.SELLER], [row])
        self.assertEqual(row['price'], 35.40)
        self.assertEqual(self.send(), 'same')

    def test_optima_preview(self):
        self.use_optima(preview=True)
        status, message = self.s.send(19, self.d, None)
        self.assertEqual(status, 'create')
        self.assertIn('Óptima a 0 para 001', message)
        self.assertFalse(self.c.ops)
        self.assertIsNone(self.links.row)

    def test_optima_existing_template_and_relink(self):
        self.send()
        self.use_optima()
        self.c.ops.clear()
        self.assertEqual(self.send(), 'same')
        self.links.row = None
        self.assertEqual(self.send(), 'same')
        self.assertFalse(self.c.db[e.SELLER])
        self.assertFalse(self.c.ops)

    def test_optima_variants_each_code(self):
        self.use_optima()
        multiple(self.d)
        self.assertEqual(self.send(), 'create')
        sku = {v['id']: v['default_code'] for v in self.c.db[e.VARIANT]}
        self.assertEqual(len(self.c.db[e.SELLER]), 2)
        for row in self.c.db[e.SELLER]:
            self.assertEqual(sku[row['product_id']], row['product_code'])
            self.assertEqual(row['product_name'], 'Foco')
            row['price'] = 51.00
        self.assertEqual(self.send(), 'same')
        self.assertEqual([r['price'] for r in self.c.db[e.SELLER]], [51, 51])

    def test_optima_does_not_duplicate_source_line(self):
        self.use_optima(preview=True)
        self.d['vendors'] = [self.optima_item()]
        status, message = self.s.send(19, self.d, None)
        self.assertIn('existente conservada', message)
        self.assertFalse(self.c.ops)
        self.s.preview = False
        self.assertEqual(self.send(), 'create')
        rows = self.c.db[e.SELLER]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['price'], 19)
        rows[0]['price'] = 40
        self.d['vendors'][0]['vals']['price'] = 0
        self.assertEqual(self.send(), 'same')
        self.t.clean_lines = True
        self.d['vendors'] = []
        self.assertEqual(self.send(), 'same')
        self.assertEqual(self.c.db[e.SELLER][0]['price'], 40)

    def test_optima_specific_source_line_single_variant(self):
        self.use_optima()
        self.d['vendors'] = [dict(self.optima_item(), variant=7)]
        self.assertEqual(self.send(), 'create')
        self.assertEqual(len(self.c.db[e.SELLER]), 1)

    def test_optima_later_source_never_adopts_local_price(self):
        self.use_optima()
        self.send()
        self.c.db[e.SELLER][0]['price'] = 25
        for specific in (True, False):
            self.d['vendors'] = [dict(self.optima_item(), specific=specific)]
            self.assertEqual(self.send(), 'same')
            self.assertEqual(len(self.c.db[e.SELLER]), 1)
            self.assertEqual(self.c.db[e.SELLER][0]['price'], 25)

    def test_optima_another_tier(self):
        self.use_optima()
        self.d['vendors'] = [self.optima_item(10)]
        self.assertEqual(self.send(), 'create')
        self.assertEqual([(r['min_qty'], r['price']) for r in self.c.db[e.SELLER]], [(10, 19), (1, 0)])
        self.assertEqual(self.send(), 'same')

    def test_optima_no_recreation_after_local_removal(self):
        self.use_optima()
        self.send()
        self.c.db[e.SELLER].clear()
        self.assertEqual(self.send(), 'same')
        self.assertFalse(self.c.db[e.SELLER])

    def test_optima_preexisting_destination_automation(self):
        self.use_optima()
        original = self.c.create
        self.d['vendors'] = [self.optima_item(price=0)]
        def automatic(model, vals):
            rid = original(model, vals)
            if model == e.TEMPLATE:
                self.c.add(e.SELLER, product_tmpl_id=rid, partner_id=64, product_id=False,
                           min_qty=1, company_id=4, price=74, currency_id=21)
            return rid
        with patch.object(self.c, 'create', side_effect=automatic):
            self.assertEqual(self.send(), 'create')
        self.assertEqual(self.send(), 'same')
        self.assertEqual([r['price'] for r in self.c.db[e.SELLER]], [74])

    def test_optima_no_special_rule_when_disabled(self):
        self.c.add('res.partner', id=64, name=OPTIMA, active=True)
        self.d['vendors'] = [seller()]
        self.assertEqual(self.send(), 'create')
        self.assertEqual([r['partner_id'] for r in self.c.db[e.SELLER]], [44])

    def test_optima_unavailable_or_ambiguous(self):
        self.use_optima(active=False)
        with self.assertRaisesRegex(e.Issue, 'Falta el proveedor'):
            self.send()
        self.c.add('res.partner', id=65, name=OPTIMA, active=True, company_id=4)
        self.c.add('res.partner', id=66, name=OPTIMA.rstrip('.'), active=True, company_id=False)
        with self.assertRaisesRegex(e.Issue, '65, 66'):
            self.send()
        self.assertFalse(self.c.ops)

    def test_optima_retry_after_create_timeout(self):
        self.use_optima()
        multiple(self.d)
        original = self.c.create
        def uncertain(model, vals):
            rid = original(model, vals)
            if model == e.SELLER:
                raise TimeoutError()
            return rid
        with patch.object(self.c, 'create', side_effect=uncertain):
            self.assertEqual(self.send(), 'error')
        self.assertEqual(len(self.c.db[e.SELLER]), 1)
        self.c.db[e.SELLER][0]['price'] = 21
        self.assertEqual(self.send(), 'update')
        self.assertEqual([r['price'] for r in self.c.db[e.SELLER]], [21, 0])
        self.assertFalse(self.links.row.children['optima']['pending'])
        self.assertEqual(self.send(), 'same')

    def test_initial_optima_independent_of_copied_vendors(self):
        self.t.excluded_ids.ids = [62]
        self.t.vendors = False
        self.d['vendors'] = None
        self.use_optima()
        self.assertEqual(self.send(), 'create')
        self.assertEqual([x['partner_id'] for x in self.c.db[e.SELLER]], [64])
        self.assertEqual(self.send(), 'same')

    def test_verify_purchase_tab_visibility(self):
        self.use_optima()
        meta = self.c.fields
        self.c.fields = lambda m: dict(meta(m), seller_ids={}) if m == e.TEMPLATE else meta(m)
        self.assertEqual(self.send(), 'error')
        self.assertIn('seller_ids', self.s.warnings[-1])
        self.assertEqual(len(self.c.db[e.SELLER]), 1)
        self.c.db[e.TEMPLATE][0]['seller_ids'] = [self.c.db[e.SELLER][0]['id']]
        self.send()
        self.assertFalse(self.s.warnings)
        self.assertEqual(len(self.c.db[e.SELLER]), 1)

    def test_verify_readback_after_creation(self):
        self.use_optima()
        old = self.c.create
        def change_on_create(model, vals):
            rid = old(model, vals)
            if model == e.SELLER:
                self.c.db[model][-1]['product_code'] = 'overridden'
            return rid
        with patch.object(self.c, 'create', side_effect=change_on_create):
            self.assertEqual(self.send(), 'error')
        self.assertIn('product_code', self.s.warnings[-1])

    def test_create_and_repeat(self):
        self.assertEqual(self.send(),'create')
        self.assertEqual(self.c.db[e.TEMPLATE][0]['categ_id'],13)
        self.assertEqual(self.c.db[e.VARIANT][0]['default_code'],'001')
        self.c.ops.clear()
        self.assertEqual(self.send(),'same')
        self.assertFalse(self.c.ops)

    def test_preview(self):
        multiple(self.d)
        self.d['vendors'] = [seller()]
        self.s.preview = True
        self.assertEqual(self.send(),'create')
        self.assertFalse(self.c.ops)
        self.assertIsNone(self.links.row)

    def test_clear_and_zero(self):
        self.send()
        self.d['price'] = 0.0
        self.d['values'].update(description=False,x_icono1=False)
        self.assertEqual(self.send(),'update')
        self.assertFalse(self.c.db[e.TEMPLATE][0]['description'])
        self.assertEqual(self.c.db[e.TEMPLATE][0]['list_price'],0.0)

    def test_original_wins(self):
        self.send()
        self.c.db[e.TEMPLATE][0]['list_price'] = 10.77
        self.assertEqual(self.send(),'update')
        self.assertEqual(self.c.db[e.TEMPLATE][0]['list_price'],42.57)

    def test_zero_on_new(self):
        self.t.price_mode = 'zero_new'
        self.send()
        self.assertEqual(self.c.db[e.TEMPLATE][0]['list_price'],0.0)
        self.send()
        self.assertEqual(self.c.db[e.TEMPLATE][0]['list_price'],42.57)

    def test_local_price(self):
        self.t.price_mode = 'local'
        self.send()
        self.c.db[e.TEMPLATE][0]['list_price'] = 77.0
        self.send()
        self.assertEqual(self.c.db[e.TEMPLATE][0]['list_price'],77.0)

    def test_legacy_availability(self):
        self.t.legacy_stock = True
        self.send()
        self.assertEqual(self.c.db[e.TEMPLATE][0]['available_threshold'],100000.0)

    def deleted_product(self):
        self.d['variants'][0]['default_code'] = '744430'
        self.d['vendors'] = [seller()]
        self.t.clean_lines = True
        self.use_optima()
        self.assertEqual(self.s.send(15110, self.d, None)[0], 'create')
        # Simulate the cascade in ALM and allocate new IDs for subsequent inserts.
        for model in (e.TEMPLATE, e.VARIANT, e.SELLER, e.IMAGE):
            self.c.db[model].clear()
            for rid in (50, 51):
                self.c.add(model, id=rid, product_tmpl_id=50, default_code='other')
        self.c.ops.clear()
        self.links.row.children[e.IMAGE] = {'88': {'id': 87, 'stamp': 'old', 'identity': {}}}
        return self.links.row

    def send_single(self):
        return self.s.send(15110, self.d, self.links.row, allow_recreate=True)

    def test_744430_recreate_with_optima(self):
        old = self.deleted_product()
        old.stamp = '2026-01-01 08:00:00'
        saved = deepcopy(old)
        self.s.preview = True
        status, message = self.send_single()
        self.assertEqual(status, 'create')
        self.assertIn('anterior ID 100', message)
        self.assertIn('Tarifa inicial de Óptima', message)
        self.assertEqual(old, saved)
        self.assertFalse(self.c.ops)
        self.s.preview = False
        status, message = self.send_single()
        self.assertEqual(status, 'create', message)
        self.assertIn('Nuevo vínculo con plantilla ID 102', message)
        self.assertIs(old, self.links.row)
        self.assertEqual((old.source_id, old.remote_id, old.codes), (15110, 102, ['744430']))
        self.assertNotEqual(old.stamp, saved.stamp)
        self.assertNotIn(e.IMAGE, old.children)
        sellers = [r for r in self.c.db[e.SELLER] if r['product_tmpl_id'] == 102]
        self.assertEqual([(r['partner_id'], r['price']) for r in sellers], [(44, 9.11), (64, 0)])
        self.assertEqual(old.children['optima']['ids'], [sellers[1]['id']])
        self.assertEqual(sellers[1]['product_code'], '744430')
        self.assertEqual(sellers[1]['min_qty'], 1)
        sellers[1]['price'] = 27.5
        self.c.ops.clear()
        self.assertEqual(self.send_single()[0], 'same')
        self.assertEqual(sellers[1]['price'], 27.5)
        self.assertFalse(self.c.ops)

    def test_recreate_excluded_destination(self):
        old = self.deleted_product()
        self.s.seed_optima = False
        self.assertEqual(self.send_single()[0], 'create')
        self.assertNotIn('optima', old.children)
        self.assertEqual([r['partner_id'] for r in self.c.db[e.SELLER]
                          if r['product_tmpl_id'] == old.remote_id], [44])

    def test_no_automatic_recreation_or_delete(self):
        old = self.deleted_product()
        with self.assertRaisesRegex(e.Issue, 'Solo el producto abierto'):
            self.s.send(15110, self.d, old)
        with self.assertRaises(e.Issue):
            e.remove(self.c, old, False)
        self.assertFalse(self.c.ops)

    def test_recreate_access_error_and_ambiguous_read(self):
        old = self.deleted_product()
        for exc in (Fault(4, 'AccessError: secret'), TimeoutError()):
            with patch.object(self.c, 'call', side_effect=exc), self.assertRaises(e.Issue) as caught:
                self.send_single()
            self.assertIn('ID 100', str(caught.exception))
            self.assertNotIn('secret', str(caught.exception))
        for records in ([{'id': 100}], None, False):
            with patch.object(self.c, 'call', return_value=records), self.assertRaises(e.Issue):
                self.send_single()
        self.assertEqual(old.remote_id, 100)
        self.assertFalse(self.c.ops)

    def test_recreate_blocked_on_different_or_archived_match(self):
        self.deleted_product()
        self.c.add(e.TEMPLATE, id=210, name='Foco', active=False)
        self.c.add(e.VARIANT, product_tmpl_id=210, default_code='744430', active=False)
        with self.assertRaisesRegex(e.Issue, '210.*100'):
            self.send_single()
        self.assertFalse(self.c.ops)

    def test_recreate_blocked_on_changed_stamp_or_hidden_template(self):
        self.deleted_product()
        self.c.add(e.VARIANT, product_tmpl_id=100, default_code='744430')
        with self.assertRaisesRegex(e.Issue, 'permisos'):
            self.send_single()
        self.c.add(e.TEMPLATE, id=100, create_date='2026-02-01 09:00:00')
        with self.assertRaisesRegex(e.Issue, 'fecha de creación'):
            self.send_single()
        self.assertFalse(self.c.ops)

    def test_recreate_blocked_on_changed_codes_or_incomplete_template(self):
        old = self.deleted_product()
        for codes in ([], ['different']):
            old.codes = codes
            with self.assertRaisesRegex(e.Issue, 'referencias actuales'):
                self.send_single()
        old.codes = ['744430']
        self.c.add(e.TEMPLATE, id=300, name='Foco')
        self.c.add(e.VARIANT, product_tmpl_id=300, default_code=False)
        with self.assertRaisesRegex(e.Issue, 'referencias vacías'):
            self.send_single()
        self.assertFalse(self.c.ops)

    def test_recreate_does_not_replace_link_on_unconfirmed_creation(self):
        old = self.deleted_product()
        saved = deepcopy(old)
        with patch.object(self.c, 'create', side_effect=TimeoutError()), self.assertRaises(e.Issue):
            self.send_single()
        self.assertEqual(old, saved)
        get = self.c.one
        def hidden(model, rid, fields):
            if model == e.TEMPLATE and rid == 102:
                return None
            return get(model, rid, fields)
        with patch.object(self.c, 'one', side_effect=hidden), self.assertRaisesRegex(e.Issue, 'ID 102'):
            self.send_single()
        self.assertEqual(old, saved)
        self.c.ops.clear()
        with self.assertRaisesRegex(e.Issue, '102.*100'):
            self.send_single()
        self.assertFalse(self.c.ops)

    def test_sku_change(self):
        self.send()
        self.d['variants'][0]['default_code'] = '001B'
        self.assertEqual(self.send(),'update')
        self.assertEqual(len(self.c.db[e.TEMPLATE]),1)
        self.assertEqual(self.links.row.codes,['001B'])

    def test_ambiguous_source(self):
        for codes in [[], [''], [' 1'], ['2','2']]:
            with self.assertRaises(e.Issue):
                e.check_skus([{'default_code':v} for v in codes])

    def test_duplicate_destination(self):
        self.send()
        self.c.add(e.VARIANT, default_code='001', product_tmpl_id=234)
        with self.assertRaises(e.Issue):
            self.send()

    def test_collision(self):
        self.send()
        self.c.add(e.VARIANT, default_code='999', product_tmpl_id=234)
        self.d['variants'][0]['default_code']='999'
        with self.assertRaises(e.Issue):
            self.send()

    def test_partial_family(self):
        self.send()
        self.c.add(e.VARIANT, default_code='other', product_tmpl_id=100)
        self.links.row=None
        with self.assertRaises(e.Issue):
            self.send()

    def test_dynamic_no_creation(self):
        multiple(self.d)
        self.d['attributes'][0]['mode']='dynamic'
        with self.assertRaises(e.Issue):
            self.send()
        self.assertFalse(self.c.ops)

    def test_no_extra_combinations(self):
        multiple(self.d)
        self.d['variants'].pop()
        with self.assertRaises(e.Issue):
            self.send()
        self.assertFalse(self.c.ops)

    def test_partial_commit_replay(self):
        self.send()
        self.links.row=None
        self.assertEqual(self.send(),'same')
        self.assertEqual(len(self.c.db[e.TEMPLATE]),1)

    def test_archived(self):
        self.send()
        self.d['values']['active']=False
        self.d['variants'][0]['active']=False
        self.send()
        self.links.row=None
        self.send()
        self.assertEqual(len(self.c.db[e.TEMPLATE]),1)
        self.assertFalse(self.c.db[e.TEMPLATE][0]['active'])

    def test_variants(self):
        multiple(self.d)
        self.assertEqual(self.send(),'create')
        self.assertEqual([x['default_code'] for x in self.c.db[e.VARIANT]],['002','001'])
        self.assertEqual([x['price_extra'] for x in self.c.db[e.PTAV]],[2.0,3.0])
        self.assertEqual(self.send(),'same')

    def test_attributes_removal(self):
        multiple(self.d)
        self.send()
        self.d['attributes'][0]['values'].pop()
        with self.assertRaises(e.Issue):
            self.send()

    def test_tags_brand(self):
        self.d['relations']['product_brand_id'] = ('product.brand','Luz')
        self.d['groups']['product_tag_ids'] = [['Exterior'],['Blanco']]
        self.send()
        self.assertEqual(len(self.c.db['product.tag']),2)
        self.assertEqual(self.send(),'same')

    def test_missing_unit(self):
        self.c.db['uom.uom'][0]['factor'] = 100.0
        with self.assertRaises(e.Issue):
            self.send()
        self.assertFalse(self.c.ops)

    def test_currency(self):
        self.c.currency = 'USD'
        with self.assertRaises(e.Issue):
            self.send()
        self.assertFalse(self.c.ops)

    def test_missing_custom(self):
        self.d['values']['x_icono8']='eA=='
        self.assertEqual(self.send(),'error')
        self.assertEqual(len(self.c.db[e.TEMPLATE]),1)

    def add_vendor_choice(self, remote_id=45):
        self.t.vendor_match_ids = [NS(partner_id=NS(id=29), remote_id=remote_id)]
        self.s = Catalog(self.c, self.t, False, self.links)

    def test_duplicate_nif_shows_ids_without_writes_in_preview(self):
        self.send()
        self.c.ops.clear()
        self.links.row = None
        self.c.add('res.partner', id=45, name='Fábrica', vat='ES123', active=True)
        self.d['vendors'] = [dict(seller(), local_id='32143')]
        self.d['price'] = 68
        self.d['values']['x_almacen_local'] = 'B1'
        self.s.preview = True
        status, message = self.s.send(19, self.d, None)
        self.assertEqual(status, 'error')
        for part in ('Tarifa 32143', 'origen ID 29', 'ID de destino 44, 45', 'Equivalencias de proveedores',
                     'Vinculación a plantilla', 'list_price', 'x_almacen_local'):
            self.assertIn(part, message)
        self.assertNotIn('ES123', message)
        self.assertFalse(self.c.ops)
        self.assertFalse(self.c.db[e.SELLER])

    def test_manual_choice_by_destination_and_repeat(self):
        self.c.add('res.partner', id=45, name='Otra', vat='ES123', active=True, company_id=4)
        self.d['vendors'] = [seller()]
        self.add_vendor_choice()
        self.s.preview = True
        self.assertEqual(self.send(), 'create')
        self.assertFalse(self.c.ops)
        self.s.preview = False
        self.assertEqual(self.send(), 'create')
        self.assertEqual(self.send(), 'same')
        self.assertEqual([x['partner_id'] for x in self.c.db[e.SELLER]], [45])
        other = NS(**dict(vars(self.t), id=6, vendor_match_ids=[]))
        self.assertEqual(Catalog(self.c, other, True, Links()).supplier(seller()), 44)

    def test_manual_choice_invalid_never_falls_back(self):
        for invalid in [dict(active=False), dict(company_id=8), dict(parent_id=10), dict(vat='ES456'), {}]:
            with self.subTest(invalid=invalid):
                self.c.db['res.partner'] = self.c.db['res.partner'][:1]
                if invalid:
                    self.c.add('res.partner', **dict(dict(id=45, name='Otra', active=True, vat='ES123'), **invalid))
                self.add_vendor_choice()
                with self.assertRaisesRegex(e.Issue, 'equivalencia'):
                    self.s.supplier(seller())
        self.add_vendor_choice(44)
        with self.assertRaisesRegex(e.Issue, 'equivalencia'):
            self.s.supplier(dict(seller(), vat=False))

    def test_manual_choice_protects_linked_supplier(self):
        self.d['vendors'] = [seller()]
        self.assertEqual(self.send(), 'create')
        self.c.add('res.partner', id=45, name='Otra', vat='ES123', active=True)
        self.add_vendor_choice()
        self.t.clean_lines = True
        self.c.ops.clear()
        self.assertEqual(self.send(), 'error')
        self.assertFalse(self.c.ops)
        self.assertEqual(self.c.db[e.SELLER][0]['partner_id'], 44)

    def test_duplicate_nif_more_than_ten_candidates(self):
        for i in range(45, 59):
            self.c.add('res.partner', id=i, name='Otra', vat='ES123', active=True)
        with self.assertRaisesRegex(e.Issue, '…'):
            self.s.supplier(dict(seller(), name='Sin coincidencia'))
        self.add_vendor_choice(58)
        self.assertEqual(self.s.supplier(seller()), 58)

    def test_archived_children_or_other_company_ignored(self):
        for i, change in enumerate([dict(active=False), dict(parent_id=9), dict(company_id=7)]):
            self.c.add('res.partner', **dict(dict(id=i+45, name='Otra', active=True, vat='ES123'), **change))
        self.assertEqual(self.s.supplier(seller()), 44)

    def test_tarifa_32143_duplicate_vat_and_different_names(self):
        self.send()
        self.links.row = None
        self.c.ops.clear()
        self.c.add('res.partner', id=45, name='Otra', vat='ES123', active=True)
        self.d['vendors'] = [dict(seller(), local_id='32143', name='OTRA')]
        self.d['price'] = 68
        self.d['values']['x_almacen_local'] = 'B1'
        self.s.preview = True
        status, message = self.s.send(19, self.d, None)
        self.assertEqual(status, 'update')
        self.assertIn('Tarifa añadida', message)
        self.assertFalse(self.c.ops)
        self.s.preview = False
        self.assertEqual(self.send(), 'update')
        self.assertEqual(self.c.db[e.SELLER][0]['partner_id'], 45)
        self.assertEqual(self.send(), 'same')

    def test_name_or_vat_for_supplier(self):
        self.assertEqual(self.s.supplier(dict(seller(), vat=False)), 44)
        self.assertEqual(self.s.supplier(dict(seller(), name='Cambiado')), 44)
        self.c.db['res.partner'][0]['vat'] = False
        self.assertEqual(self.s.supplier(seller()), 44)

    def test_vendor_conflicting_identity(self):
        self.c.add('res.partner', id=45, name='Otra', vat='ES456', active=True)
        for vat in ('ES123', 'ES999'):
            with self.assertRaises(e.Issue):
                self.s.supplier(dict(seller(), vat=vat, name='Otra'))
        self.assertFalse(self.c.ops)

    def test_vendor_same_name_distinct_vat(self):
        self.c.add('res.partner', id=45, name='Fábrica', vat='ES456', active=True)
        self.assertEqual(self.s.supplier(dict(seller(), vat='ES456')), 45)
        with self.assertRaises(e.Issue):
            self.s.supplier(dict(seller(), vat=False))

    def test_vendor_match_beyond_first_page(self):
        for i in range(45, 59):
            self.c.add('res.partner', id=i, name='Otra', vat='ES123', active=True)
            self.c.add('res.partner', id=i+100, name='Especial', vat='ES999', active=True)
        self.c.add('res.partner', id=500, name='Especial', vat='ES123', active=True)
        self.assertEqual(self.s.supplier(dict(seller(), name='Especial')), 500)

    def test_supplier(self):
        self.d['vendors']=[seller()]
        self.assertEqual(self.send(),'create')
        self.d['vendors'][0]['vals'].update(price=5.0, min_qty=9.0)
        self.assertEqual(self.send(),'update')
        self.assertEqual(len(self.c.db[e.SELLER]),1)
        self.assertEqual(self.c.db[e.SELLER][0]['price'],5.0)
        self.assertEqual(self.c.db[e.SELLER][0]['partner_id'],44)
        self.assertEqual(self.send(),'same')

    def test_variant_supplier(self):
        multiple(self.d)
        self.d['vendors']=[dict(seller(),variant=7)]
        self.send()
        self.assertEqual(self.c.db[e.SELLER][0]['product_id'],101)

    def test_supplier_missing(self):
        self.c.db['res.partner'].clear()
        self.d['vendors']=[seller()]
        self.assertEqual(self.send(),'error')
        self.assertFalse(self.c.db[e.SELLER])
        self.assertTrue(self.c.db[e.TEMPLATE])

    def test_supplier_excluded(self):
        self.d['vendors']=[seller()]
        self.send()
        self.t.excluded_ids.ids=[29]
        self.t.clean_lines=True
        self.d['vendors']=[]
        self.send()
        self.assertEqual(len(self.c.db[e.SELLER]),1)

    def test_removed_supplier(self):
        self.d['vendors']=[seller()]
        self.send()
        self.d['vendors']=[]
        self.send()
        self.assertTrue(self.c.db[e.SELLER])
        self.t.clean_lines=True
        self.send()
        self.assertFalse(self.c.db[e.SELLER])

    def test_gallery(self):
        self.d['gallery']=[dict(local_id='3',variant=False,name='Vista',sequence=1,
                                image_1920='eA==', video_url=False)]
        self.assertEqual(self.send(),'create')
        self.d['gallery'][0].update(sequence=2, image_1920='eQ==')
        self.assertEqual(self.send(),'update')
        self.assertEqual(len(self.c.db[e.IMAGE]),1)
        self.assertEqual(self.c.db[e.IMAGE][0]['image_1920'],'eQ==')

    def test_delete_unlinked(self):
        self.assertEqual(e.remove(self.c,None,False)[0],'skip')
        self.assertFalse(self.c.ops)

    def test_delete_preview(self):
        self.send()
        self.c.ops.clear()
        self.assertEqual(e.remove(self.c,self.links.row,True)[0],'delete')
        self.assertFalse(self.c.ops)

    def test_delete(self):
        self.send()
        self.assertEqual(e.remove(self.c,self.links.row,False)[0],'delete')
        self.assertFalse(self.c.db[e.TEMPLATE])

    def test_archive_on_fault(self):
        self.send()
        self.c.failure=Fault(1,'AccessError')
        self.assertEqual(e.remove(self.c,self.links.row,False)[0],'archive')
        self.assertFalse(self.c.db[e.TEMPLATE][0]['active'])

    def test_timeout_unknown(self):
        self.send()
        self.c.failure=TimeoutError()
        with self.assertRaises(TimeoutError):
            e.remove(self.c,self.links.row,False)
        self.assertTrue(self.c.db[e.TEMPLATE][0]['active'])

    def test_unsafe_delete(self):
        self.send()
        self.c.db[e.VARIANT][0]['default_code']='changed'
        with self.assertRaises(e.Issue):
            e.remove(self.c,self.links.row,False)

    def test_company(self):
        self.send()
        self.c.db[e.TEMPLATE][0]['company_id']=[7,'Otra']
        with self.assertRaises(e.Issue):
            self.send()

    def test_no_secrets(self):
        for exc in (Fault(4,'AccessError: secret'), RuntimeError('secret'), OSError('secret')):
            self.assertNotIn('secret',e.error_text(exc))

    def test_https(self):
        for url in ('ftp://a','https://a:q@b','https://a/path','https://a:0'):
            with self.assertRaises(e.Issue):
                e.endpoint(url)

    def test_html_744430_create_and_update(self):
        class Html(str):
            pass
        self.d['variants'][0]['default_code'] = '744430'
        self.d['values']['out_of_stock_message'] = Html('<p>Consulte disponibilidad &amp; plazo</p>')
        self.s.preview = True
        self.assertEqual(self.send(), 'create')
        self.assertFalse(self.c.ops)
        self.s.preview = False
        self.assertEqual(self.send(), 'create')
        row = self.c.db[e.TEMPLATE][0]
        self.assertIs(type(row['out_of_stock_message']), str)
        self.assertEqual(row['out_of_stock_message'], self.d['values']['out_of_stock_message'])
        self.d['values']['out_of_stock_message'] = Html('<p>Disponible</p>')
        self.assertEqual(self.send(), 'update')
        self.assertIs(type(row['out_of_stock_message']), str)
        self.assertEqual(row['out_of_stock_message'], '<p>Disponible</p>')
        self.assertEqual(self.send(), 'same')

    def test_preview_and_real_report_same_field_without_writing(self):
        self.d['values']['x_almacen_local'] = object()
        for preview in (True, False):
            self.s.preview = preview
            with self.assertRaisesRegex(e.Issue, 'Alta.*product.template.*x_almacen_local.*TypeError'):
                self.send()
            self.assertFalse(self.c.ops)

    def test_xmlrpc_deep_field_path(self):
        with self.assertRaisesRegex(e.Issue, r'attribute_line_ids\[0\]\[2\].value_ids\[0\].*TypeError'):
            self.s.create(e.TEMPLATE, {'attribute_line_ids': [[0, 0, {'value_ids': [None]}]]})
        self.assertFalse(self.c.ops)

    def test_invalid_xml_or_numbers(self):
        for value in (float('nan'), float('inf'), 2**32, 'private\x0b', 'private\ud800'):
            with self.assertRaises(e.Issue) as caught:
                self.s.write(e.TEMPLATE, 12, {'x_almacen_local': value})
            self.assertIn('Actualización', str(caught.exception))
            self.assertIn('x_almacen_local', str(caught.exception))
            self.assertNotIn('private', str(caught.exception))
        self.assertFalse(self.c.ops)

    def test_variants_checked_in_preview(self):
        self.d['variants'][0]['standard_price'] = object()
        self.s.preview = True
        self.assertEqual(self.send(), 'error')
        self.assertIn('product.product', self.s.warnings[0])
        self.assertIn('standard_price', self.s.warnings[0])
        self.assertFalse(self.c.ops)

    def test_diagnose_supplier_and_partial_progress(self):
        self.d['vendors'] = [seller()]
        self.d['vendors'][0]['vals']['product_name'] = object()
        status, message = self.s.send(19, self.d, None)
        self.assertEqual(status, 'error')
        for part in ('Plantilla creada', 'Tarifa 18', 'product.supplierinfo', 'product_name', 'TypeError'):
            self.assertIn(part, message)
        self.assertFalse(self.c.db[e.SELLER])

    def test_fault_field_is_identified_without_values_or_replay(self):
        for message, field in [
                ('ValueError: Wrong value for product.template.x_almacen_local: private', 'x_almacen_local'),
                ('ValueError: Invalid field "x_almacen_local" on model product.template private', 'x_almacen_local'),
                ('ValidationError: Campo: Dato obligatorio (x_extra) private', 'x_extra'),
                ('NotNullViolation: null value in column "x_extra" private', 'x_extra')]:
            with patch.object(self.c, 'create', side_effect=Fault(1, message)) as remote:
                with self.assertRaises(e.Issue) as caught:
                    self.send()
            self.assertEqual(remote.call_count, 1)
            text = str(caught.exception)
            self.assertIn('Campo indicado por Odoo: ' + field, text)
            self.assertIn('Alta · product.template', text)
            self.assertNotIn('private', text)
            self.assertNotIn('Foco', text)

    def test_update_unidentified_fault(self):
        self.send()
        self.d['price'] = 53
        self.d['values']['description'] = 'private'
        with patch.object(self.c, 'write', side_effect=Fault(1, 'TypeError: private')) as remote:
            with self.assertRaises(e.Issue) as caught:
                self.send()
        self.assertEqual(remote.call_count, 1)
        message = str(caught.exception)
        for part in ('Actualización', 'product.template', 'ID 100', 'Campo sin identificar',
                     'TypeError en destino', 'description', 'list_price'):
            self.assertIn(part, message)
        self.assertNotIn('private', message)

    def test_variant_comparison_field(self):
        with self.assertRaisesRegex(e.Issue, 'Comparación.*product.product.*standard_price.*TypeError'):
            e.changed({'standard_price': 5.2}, {'standard_price': 'private'}, e.VARIANT)

    def test_error_after_create_identifies_remote_id(self):
        with patch.object(self.links, 'create', side_effect=TypeError('private')):
            with self.assertRaises(e.Issue) as caught:
                self.send()
        self.assertIn('opos.link', str(caught.exception))
        self.assertIn('ID 100', str(caught.exception))
        self.assertNotIn('private', str(caught.exception))
        self.assertEqual(len(self.c.db[e.TEMPLATE]), 1)

    def test_input_types(self):
        from datetime import date
        vals = {'type': False, 'list_price': 0.0, 'date_start': date(2026, 12, 21),
                'product_tag_ids': [(6, 0, [1])]}
        clean = e.prepare_values('Alta', e.TEMPLATE, vals, True)
        self.assertIs(clean['type'], False)
        self.assertIs(type(clean['list_price']), float)
        self.assertEqual(clean['date_start'], '2026-12-21')
        self.assertEqual(clean['product_tag_ids'], [[6, 0, [1]]])

    def test_744430_xmlrpc_roundtrip(self):
        from threading import Thread
        from xmlrpc.server import SimpleXMLRPCServer, SimpleXMLRPCRequestHandler
        try:
            from markupsafe import Markup
        except ImportError:
            class Markup(str):
                pass

        class Handler(SimpleXMLRPCRequestHandler):
            rpc_paths = ('/xmlrpc/2/common', '/xmlrpc/2/object')

        calls = []
        def execute(db, uid, password, model, method, args, kwargs):
            if model == 'res.users':
                return [{'company_id': [4, 'Demo'], 'company_ids': [4]}]
            if model == 'res.company':
                return [{'currency_id': [21, 'EUR']}]
            if model == 'res.currency':
                return [{'name': 'EUR'}]
            calls.append(method)
            if method == 'create':
                self.assertEqual(args[0]['out_of_stock_message'], '<p>Ámbar &amp; luz</p>')
                self.assertEqual(args[0]['default_code'], '744430')
                return 100
            if 'x_icono1' in args[1]:
                raise Fault(4, 'ValueError: Wrong value for product.template.x_icono1: private')
            self.assertEqual(args[1]['out_of_stock_message'], '<p>Nuevo</p>')
            return True

        with SimpleXMLRPCServer(('127.0.0.1', 0), requestHandler=Handler, logRequests=False) as server:
            server.register_function(lambda *args: 8, 'authenticate')
            server.register_function(execute, 'execute_kw')
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                url = 'http://127.0.0.1:%d' % server.server_address[1]
                client = e.Client(url, 'demo', 'demo', 'demo-only', 4)
                sender = Catalog(client, self.t, True, self.links)
                vals = dict(default_code='744430', out_of_stock_message=Markup('<p>Ámbar &amp; luz</p>'))
                sender.create(e.TEMPLATE, vals)
                self.assertEqual(calls, [])
                sender.preview = False
                rid = sender.create(e.TEMPLATE, vals)
                self.assertEqual(rid, 100)
                sender.write(e.TEMPLATE, rid, dict(out_of_stock_message=Markup('<p>Nuevo</p>')))
                with self.assertRaises(e.Issue) as caught:
                    sender.write(e.TEMPLATE, rid, dict(x_icono1='private', name='secret'))
                self.assertIn('Campo indicado por Odoo: x_icono1', str(caught.exception))
                self.assertNotIn('private', str(caught.exception))
                self.assertNotIn('secret', str(caught.exception))
                self.assertEqual(calls, ['create', 'write', 'write'])
            finally:
                server.shutdown()
                thread.join()

    def test_client(self):
        with patch.object(e.rpc,'ServerProxy') as proxy:
            obj=proxy.return_value
            obj.authenticate.return_value=6
            obj.execute_kw.side_effect=[[{'company_id':[1,'A'],'company_ids':[1]}],
                                        [{'currency_id':[1,'EUR']}],[{'name':'EUR'}],True]
            client=e.Client('https://example.invalid','demo','sync','test-key',0)
            client.write(e.TEMPLATE,99,{'name':'Foco'})
            args=obj.execute_kw.call_args.args
            self.assertEqual(args[3:6], (e.TEMPLATE,'write',[[99],{'name':'Foco'}]))
            self.assertFalse(args[6]['context']['active_test'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
