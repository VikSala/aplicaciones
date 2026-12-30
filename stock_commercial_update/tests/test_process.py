"""Portable regression suite. No Odoo database or remote service is required."""
import datetime
import json
import sys
import types
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock
from xmlrpc.client import Fault
from openpyxl import Workbook, load_workbook

if __package__:
    from .. import commercial as c, workbook as w, rpc, backend
else:
    pkg = types.ModuleType('mock_ocu')
    pkg.__path__ = [str(Path(__file__).resolve().parents[1])]
    sys.modules[pkg.__name__] = pkg
    from mock_ocu import commercial as c, workbook as w, rpc, backend


def book(rows, title='Sheet'):
    wb = Workbook()
    ws = wb.active
    ws.title = title
    for row in rows:
        ws.append(row)
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def docs():
    return dict(
        stock=book([['Stock'], [], ['SKU', 'Stock ES', 'Stock BG', 'Próx. Llegada BG'],
                    ['001', 24, 10, ''], [2, 0, 15, ''], ['3.0', 0, -5, datetime.date(2027, 1, 5)],
                    ['4', 0, 0, None], ['5', 1, 0, None], ['6', 0, 2, None], ['7', 0, 0, None]]),
        measures=book([['SKU', 'MEDIDA'], ['001', '(10 METER ROLL)'], ['2', '(5 METER ROLL)'],
                       ['5', '10PCS/SET'], ['6', '6PCS/SET']]),
        page=book([['SKU'], ['001'], ['2'], [3], [4], ['001']]),
        scraped=book([['Categoría', 'SKU'], ['Descatalogados', '3'], ['Descatalogados', '4'],
                      ['Descatalogados', '7'], ['Nuevos Productos', '2'], ['Nuevos Productos', '5'],
                      ['Nuevos Productos', '8']], 'ES'))


def local():
    return {s: 0 for s in ('001', '2', '3', '4', '5', '6', '7')}


def template(code, **values):
    return dict(dict(name='[VD-1] Foco ' + code, active=True, x_icono8=False,
                     product_brand_id=False, qty_available=0,
                     out_of_stock_message=False, allow_out_of_stock_order=True,
                     x_almacen_local=0, x_transit_stock_custom=0, x_almacen1_custom=0), **values)


def variant(code, rid=11, tid=1):
    return dict(id=rid, product_tmpl_id=[tid, 'Foco'], default_code=code, active=True)


class TestWorkbook(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.docs = docs()
        cls.data = w.parse(cls.docs)
        cls.result = w.classify(cls.data, local())

    def test_rolls_sets_negative_and_date(self):
        rows = self.data['stock']
        self.assertEqual(rows['001'][:2], (2, 1))
        self.assertEqual(rows['2'][:2], (0, 3))
        self.assertEqual(rows['5'][0], 10)
        self.assertEqual(rows['6'][1], 12)
        self.assertEqual(rows['3'][1], 0)
        self.assertIn('2027-01-05', rows['3'][2])

    def test_replace_stock_without_replacing_others(self):
        revised = dict(self.docs, stock=book([[], [], ['SKU', 'stock es', 'Stock BG', 'Prox llegada BG'],
                                            ['001', 95, 4, '']]))
        data = w.parse(revised)
        self.assertEqual(data['stock']['001'][0], 9)
        for group in ('VS', 'VN', 'VD'):
            self.assertEqual(self.data[group], data[group])

    def test_reject_wrong_input(self):
        for slot in w.FILES:
            with self.subTest(slot=slot), self.assertRaises(rpc.Issue):
                w.parse(dict(self.docs, **{slot: b'bad'}))

    def test_no_es_sheet(self):
        with self.assertRaisesRegex(rpc.Issue, 'hoja ES'):
            w.parse(dict(self.docs, scraped=book([['SKU', 'Categoría']])))

    def test_missing_header(self):
        with self.assertRaisesRegex(rpc.Issue, 'Stock BG'):
            w.parse(dict(self.docs, stock=book([[], [], ['SKU', 'Stock ES']])))

    def test_empty_values(self):
        with self.assertRaisesRegex(rpc.Issue, 'cantidades'):
            w.parse(dict(self.docs, stock=book([[], [], ['SKU', 'Stock ES', 'Stock BG', 'Próx. Llegada BG'],
                                                ['a', None, None, '']])))

    def test_quantity_errors(self):
        for value in ('error', 'inf', 'nan'):
            with self.assertRaises(rpc.Issue):
                w.number(value, 'fila 1')
        self.assertEqual(w.number('2,9', 'row'), 2)

    def test_conflicting_input(self):
        for key, value in [('measures', book([['SKU','MEDIDA'],['3','A'],['3','B']])),
                            ('stock', book([[], [], ['SKU','Stock ES','Stock BG','Próx. Llegada BG'],
                                           ['3', 1, 0, None], ['3', 0, 1, None]]))]:
            with self.assertRaisesRegex(rpc.Issue, 'distintas'):
                w.parse(dict(self.docs, **{key: value}))

    def test_classification(self):
        self.assertEqual(self.result['columns']['VS'], ['001','2'])
        self.assertEqual(self.result['columns']['VD'], ['3'])
        self.assertEqual(self.result['columns']['VN'], ['5','8'])
        self.assertEqual(self.result['columns']['VZ'], ['4','7'])
        self.assertEqual(self.result['columns']['Novedades VN'], ['8'])
        self.assertEqual(self.result['upcoming'], {'3'})

    def test_conflicting_prefix(self):
        data = dict(self.data, VN=['4', '7'])
        result = w.classify(data, local())
        self.assertIn('7', result['conflicts'])
        self.assertNotIn('7', result['prefixes'])

    def test_vz_needs_known_quantity(self):
        qty = local()
        del qty['7']
        qty['4'] = 1
        self.assertEqual(w.classify(self.data, qty)['columns']['VZ'], [])

    def test_excel_result(self):
        data = dict(self.data, VS=['=TEST'])
        output = w.report(data, self.result)
        wb = load_workbook(BytesIO(output))
        self.assertEqual(wb.sheetnames, ['Madrid', 'Bulgaria', 'VS', 'Odoo', 'VD', 'VN', 'Resultado', 'Proximamente'])
        self.assertEqual(wb['Madrid']['A2'].value, '001')
        self.assertEqual(wb['VS']['A2'].data_type, 's')
        self.assertEqual(wb['Proximamente']['A2'].value, '3')
        self.assertEqual(wb['Resultado']['D2'].value, '4')
        wb.close()

    def test_prefix_suffix_message(self):
        vals, flag = c.commercial_values('001', template('001'), self.result)
        self.assertEqual(vals['name'], '[VS-1] Foco 001')
        self.assertEqual(vals['out_of_stock_message'], c.MSG_MADRID)
        self.assertFalse(flag)

    def test_zero_in_madrid_does_not_hide_bg_or_arrival(self):
        vals, _ = c.commercial_values('2', template('2'), self.result)
        self.assertEqual(vals['out_of_stock_message'], c.MSG_BULGARIA)
        vals, _ = c.commercial_values('3', template('3'), self.result)
        self.assertEqual(vals['out_of_stock_message'], c.MSG_PROX)
        self.assertFalse(vals['allow_out_of_stock_order'])

    def test_new_vz(self):
        vals, flag = c.commercial_values('4', template('4'), self.result)
        self.assertTrue(flag)
        self.assertEqual(vals['description'], c.NOTA_INTERNA)
        self.assertEqual(vals['out_of_stock_message'], c.OUT_OF_STOCK_MSG)
        self.assertEqual(vals['available_threshold'], 100000)
        self.assertFalse(vals['allow_out_of_stock_order'])
        self.assertTrue(vals['show_availability'])
        self.assertNotIn('categ_id', vals)

    def test_vz_own_icon(self):
        vals, flag = c.commercial_values('4', template('4', x_icono8='other'), self.result)
        self.assertFalse(flag)
        self.assertNotIn('description', vals)
        self.assertTrue(vals['name'].startswith('[VZ'))

    def test_name_exceptions(self):
        for name in ('[VD] **', '[VQ226] Foco', 'Sin prefijo', '[VZ] Foco'):
            vals, icon = c.commercial_values('4', template('4', name=name), self.result)
            self.assertFalse(icon)
            self.assertNotIn('name', vals)

    def test_source_sum(self):
        self.assertEqual(c.quantities({'a': 3, 'b': 1}, {'a': 5, 'c': 8}), {'a': 8, 'b': 1})
        self.assertEqual(c.quantities({'a': 3}, {}), {'a': 3})
        with self.assertRaises(rpc.Issue):
            c.quantities({}, {})

    def test_duplicated_qty(self):
        with self.assertRaises(rpc.Issue):
            c.stock_index([dict(default_code='A', qty_available=4)] * 2, 'OSE')

    def test_ambiguous_template(self):
        plan, skipped = c.build_plan([variant('001'), variant('2', 12)], {1: template('001')},
                                      {1}, self.result, dict.fromkeys([c.ES,c.BG,c.LOCAL], c.T))
        self.assertFalse(plan)
        self.assertEqual(skipped, ['1'])

    def test_vtac_missing_rows_only(self):
        rows = [variant('001'), variant('999', 12, 2), variant('1000', 13, 3)]
        templates = {i: template(str(i), x_transit_stock_custom=3) for i in [1,2,3]}
        plan, _ = c.build_plan(rows, templates, {1,2}, self.result, dict.fromkeys([c.ES,c.BG,c.LOCAL], c.T))
        by_id = {i: a['values'] for a in plan for i in a['ids']}
        self.assertEqual(by_id[1][c.ES], 2)
        self.assertEqual(by_id[2][c.ES], 0)
        self.assertNotIn(3, by_id)

    def test_no_ose_match_preserves_alicante_even_for_vtac(self):
        data = dict(self.result, local={'001': 0}, mirror=True)
        rows = [variant('001'), variant('999', 12, 2)]
        templates = {i: template(str(i), x_almacen_local=17, x_transit_stock_custom=3) for i in [1,2]}
        plan, _ = c.build_plan(rows, templates, {1,2}, data, dict.fromkeys([c.ES,c.BG,c.LOCAL], c.T))
        by_id = {i: a['values'] for a in plan for i in a['ids']}
        self.assertEqual(by_id[1][c.LOCAL], 0)
        self.assertNotIn(c.LOCAL, by_id[2])
        self.assertEqual(by_id[2][c.ES], 0)

    def test_ose_only(self):
        rows = [variant('001')]
        result = dict(self.result, local={'001': 23})
        plan, _ = c.build_plan(rows, {1: template('001')}, {1}, result, {c.LOCAL: c.P, c.ES: c.T, c.BG: c.T})
        self.assertIn(dict(model=c.P, ids=[11], values={c.LOCAL:23}, icon=False), plan)
        self.assertTrue(any(step['values'].get(c.ES) == 2 for step in plan))

    def test_gallery_and_idempotence(self):
        db = Demo()
        plan, _ = c.prepare(db, self.result)
        for item in json.loads(json.dumps(plan)):
            c.apply(db, item, 'imagebytes')
        self.assertEqual(db.images[0]['sequence'], 2)
        self.assertEqual(len(db.images), 2)
        self.assertEqual(db.images[1]['sequence'], 0)
        self.assertEqual(db.templates[0]['x_icono8'], 'imagebytes')
        self.assertEqual(c.prepare(db, self.result)[0], [])
        c.ensure_gallery(db, [1], 'imagebytes')
        self.assertEqual(len(db.images), 2)
        self.assertEqual(db.images[0]['sequence'], 2)

    def test_remote_fault_protects_values(self):
        client = rpc.Client.__new__(rpc.Client)
        client.db, client.uid, client.password, client.ctx = 'test', 1, 'secret', {}
        client.api = types.SimpleNamespace(execute_kw=Mock(side_effect=Fault(2, 'AccessError: secret')))
        with self.assertRaisesRegex(rpc.Issue, 'AccessError') as ctx:
            client.call(c.T, 'write', [[1], {'name': 'secret'}])
        self.assertNotIn('secret', str(ctx.exception))

    def test_legacy_ignores_archives_and_nonpositive_before_duplicate_check(self):
        rows = [dict(default_code='001', active=False, qty_available=80),
                dict(default_code='001', active=True, qty_available=0),
                dict(default_code='001', active=True, qty_available=0.25),
                dict(default_code='002', active=True, qty_available=-7),
                dict(default_code='003', active=False, qty_available=50),
                dict(default_code='004', active=True, qty_available=None)]
        result = c.stock_index(rows, 'Odoo 16', available_only=True)
        self.assertEqual(result, {'001': 0.25})
        ose = {'001': 2, '002': 5, '003': 1, '004': 0}
        self.assertEqual(c.quantities(ose, result), dict(ose, **{'001': 2.25}))

    def test_legacy_true_duplicates_still_block(self):
        rows = [dict(default_code='001', active=True, qty_available=n) for n in (1, 2)]
        with self.assertRaisesRegex(rpc.Issue, 'duplicados'):
            c.stock_index(rows, 'Odoo 16', available_only=True)

    def test_ose_keeps_original_stock_domain(self):
        def execute(model, method, args, **kw):
            if method == 'fields_get':
                return {'qty_available':{}, 'default_code':{}}
            self.assertEqual(args[0][:2], [('company_id', 'in', [False, 1]), ('default_code', '!=', False)])
            self.assertEqual(len(args[0]), 3)
            return [] if ('id', '>', 3) in args[0] else [
                dict(id=1, default_code='a', qty_available=-1),
                dict(id=2, default_code='b', qty_available=0),
                dict(id=3, default_code='c', qty_available=3)]
        client = types.SimpleNamespace(company=1, ctx={}, call=execute)
        db = backend.Backend(client=client)
        self.assertIs(client.ctx['active_test'], False)
        self.assertEqual(db.stock('OSE'), {'a':-1, 'b':0, 'c':3})

    def test_legacy_invalid_response_not_treated_as_zero(self):
        for invalid in (False, None, {}):
            client = types.SimpleNamespace(company=2, ctx={}, call=Mock(return_value=invalid))
            db = backend.Backend(client=client, legacy=True)
            with self.assertRaisesRegex(rpc.Issue, 'respuesta de stock'):
                db.find(c.P, [], ['qty_available'])

    def test_company_and_read_only_16(self):
        calls = []
        def execute(model, method, args, **kw):
            calls.append(method)
            if method == 'fields_get':
                return {'qty_available':{}, 'default_code':{}, 'active':{}}
            self.assertIn(('company_id', 'in', [False, 2]), args[0])
            self.assertIn(('active', '=', True), args[0])
            self.assertIn(('product_tmpl_id.active', '=', True), args[0])
            self.assertIn(('qty_available', '>', 0), args[0])
            self.assertIn(('default_code', 'in', ['4']), args[0])
            self.assertIn('active', kw['fields'])
            return [] if ('id', '>', 12) in args[0] else [dict(id=12, default_code='4', qty_available=3, active=True)]
        client = types.SimpleNamespace(company=2, ctx={}, call=execute)
        db = backend.Backend(client=client, legacy=True)
        self.assertEqual(db.stock('16', ['4']), {'4':3})
        self.assertEqual(client.ctx['allowed_company_ids'], [2])
        self.assertIs(client.ctx['active_test'], True)
        self.assertEqual(calls, ['fields_get','search_read','search_read'])

    def test_physical_stock_and_categories_guard(self):
        db = backend.Backend()
        for vals in ({'qty_available':0}, {'categ_id': 3}):
            with self.assertRaises(rpc.Issue):
                db.write(c.P, [1], vals)

    def test_client_http_authentication_and_read(self):
        from xmlrpc.server import SimpleXMLRPCServer, SimpleXMLRPCRequestHandler
        from threading import Thread
        class Handler(SimpleXMLRPCRequestHandler):
            rpc_paths = ('/xmlrpc/2/common', '/xmlrpc/2/object')
        def execute(db, uid, password, model, method, args, kwargs):
            self.assertEqual((db, uid, password), ('demo', 8, 'test-only'))
            if model == 'res.users':
                return [{'id':8,'company_id':[1,'Main'],'company_ids':[1, 2]}]
            self.assertEqual(kwargs['context']['allowed_company_ids'], [2])
            self.assertIs(kwargs['context']['active_test'], True)
            if method == 'fields_get':
                return {'qty_available':{}, 'default_code':{}, 'active':{}}
            self.assertEqual(method, 'search_read')
            if ['id', '>', 7] in args[0]:
                return []
            self.assertIn(['active', '=', True], args[0])
            self.assertIn(['product_tmpl_id.active', '=', True], args[0])
            self.assertIn(['qty_available', '>', 0], args[0])
            return [dict(id=7, default_code='001', qty_available=17, active=True)]
        with SimpleXMLRPCServer(('127.0.0.1', 0), requestHandler=Handler, logRequests=False) as server:
            server.register_function(lambda db, login, password, opt: 8 if password == 'test-only' else False,
                                     'authenticate')
            server.register_function(execute, 'execute_kw')
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                url = 'http://localhost:%d' % server.server_address[1]
                client = rpc.Client(url, 'demo', 'demo', 'test-only', 2)
                self.assertEqual(backend.Backend(client=client, legacy=True).stock('16', ['001']), {'001':17})
                with self.assertRaisesRegex(rpc.Issue, 'rechazado'):
                    rpc.Client(url, 'demo', 'demo', 'invalid', 2)
                with self.assertRaisesRegex(rpc.Issue, 'autorizada'):
                    rpc.Client(url, 'demo', 'demo', 'test-only', 3)
            finally:
                server.shutdown()
                thread.join()

    def test_url(self):
        for url in ('http://odoo16:8069', 'http://192.0.2.1:8073', 'https://test.invalid'):
            self.assertEqual(rpc.endpoint(url+'/'), url)
        for url in ('https://u:pw@test.invalid', 'http://server/web', 'ftp://host'):
            with self.assertRaises(rpc.Issue):
                rpc.endpoint(url)


class Demo:
    def __init__(self):
        self.images = [dict(id=98, product_tmpl_id=1, sequence=1, name='Detail')]
        self.templates = [dict(template('4'), id=1)]
        self.variants = [variant('4')]

    def scope(self):
        return []

    def fields(self, model):
        return dict.fromkeys(c.BASIC+c.EXTRA+[c.LOCAL,c.ES,c.BG,'product_brand_id'])

    def require(self, model, fields):
        return None

    def find(self, model, domain, fields):
        if model == c.P and fields == ['default_code', c.LOCAL]:
            return [dict(default_code=v['default_code'], x_almacen_local=self.templates[0][c.LOCAL])
                    for v in self.variants]
        return {c.T: self.templates, c.I: self.images, c.P: self.variants}[model]

    def write(self, model, ids, vals):
        for record in self.find(model, [], []):
            if record['id'] in ids:
                record.update(vals)

    def create_images(self, data):
        self.images.extend([dict(item, id=100+i) for i,item in enumerate(data)])



class TestStockNotice(unittest.TestCase):
    def setUp(self):
        self.db = Demo()
        self.row = self.db.templates[0]
        self.row.update(product_brand_id=[2, 'Marca'], name='Foco',
                        out_of_stock_message=c.MSG_MADRID)
        self.db.write = Mock(wraps=self.db.write)
        self.result = dict(stock={'4': (0, 0, '')}, local={'4': 0}, prefixes={}, upcoming=set())

    def run_plan(self):
        plan, skipped = c.prepare(self.db, self.result)
        self.assertFalse(skipped)
        for action in json.loads(json.dumps(plan)):
            c.apply(self.db, action, None)

    def test_exact_message_and_only_one_field(self):
        before = dict(self.row)
        self.run_plan()
        self.db.write.assert_called_once_with(c.T, [1], {'out_of_stock_message': c.NO_STOCK_MSG})
        self.assertEqual(self.row, dict(before, out_of_stock_message=c.NO_STOCK_MSG))
        for text in ('ACTUALMENTE NO HAY STOCK DISPONIBLE.',
                     'Comuníquese con nosotros para ofrecerle un producto similar con stock inmediato.',
                     'Contacto:', 'mailto:comercial@optimaluz.com', 'WhatsApp / Telegram / Móvil: (+34) 610 139 920',
                     'Teléfono: (+34) 966 116 649'):
            self.assertIn(text, c.NO_STOCK_MSG)
        self.assertNotIn('DESCATALOGADO', c.NO_STOCK_MSG)
        self.run_plan()
        self.assertEqual(self.db.write.call_count, 1)

    def test_empty_or_contains_text(self):
        for message in (False, None, '', '  ', '<p><br></p>', '<div><p>&nbsp;</p></div>',
                        'Antes HAGA YA SU PEDIDO después', c.MSG_BULGARIA,
                        '<p>Haga ya su <b>pedido</b> aquí</p>'):
            with self.subTest(message=message):
                self.row.update(out_of_stock_message=message)
                self.run_plan()
                self.assertEqual(self.row['out_of_stock_message'], c.NO_STOCK_MSG)

    def test_other_messages_excluded(self):
        for value in (c.MSG_PROX, c.OUT_OF_STOCK_MSG, c.NO_STOCK_MSG, 'Haga ya su reserva',
                      '<p>Pregunte por disponibilidad.</p>', '<img src="/web/content/99"/>'):
            with self.subTest(value=value):
                self.row.update(out_of_stock_message=value)
                self.run_plan()
                self.assertEqual(self.row['out_of_stock_message'], value)
        self.db.write.assert_not_called()

    def test_each_of_four_fields_must_equal_zero(self):
        for key in ('qty_available', c.LOCAL, c.BG, c.ES):
            for value in (-1, 0.001, 3, None):
                with self.subTest(key=key, value=value):
                    self.row[key] = value
                    self.assertEqual(c.apply_notice(self.db, [1], []), 0)
                    self.row[key] = 0
        self.db.write.assert_not_called()

    def test_identity_state_and_changes_between_batches(self):
        for change in (dict(product_brand_id=[9, 'Marca']), dict(product_brand_id=False),
                       dict(active=False), dict(out_of_stock_message='Actualizado manualmente'),
                       dict(qty_available=1), {c.LOCAL: 2}):
            with self.subTest(change=change):
                plan, _ = c.prepare(self.db, self.result)
                self.assertEqual(len(plan), 1)
                original = self.row.copy()
                self.row.update(change)
                self.assertEqual(c.apply(self.db, plan[0], None), 0)
                self.row.update(original)
        self.db.write.assert_not_called()

    def test_check_new_stock_after_existing_updates(self):
        self.row.update({c.LOCAL: 12, c.ES: 7, c.BG: 4})
        self.run_plan()
        self.assertEqual(self.row['out_of_stock_message'], c.NO_STOCK_MSG)
        self.assertEqual(self.db.write.call_count, 2)
        self.assertEqual(self.db.write.call_args.args[2], {'out_of_stock_message': c.NO_STOCK_MSG})
        self.result['local']['4'] = 1
        self.row['out_of_stock_message'] = False
        self.run_plan()
        self.assertFalse(self.row['out_of_stock_message'])

    def test_upcoming_and_supplier_stock_precedence(self):
        self.result['upcoming'].add('4')
        self.run_plan()
        self.assertEqual(self.row['out_of_stock_message'], c.MSG_PROX)
        for madrid, bulgaria, expected in ((2, 0, c.MSG_MADRID), (0, 2, c.MSG_BULGARIA)):
            self.row['out_of_stock_message'] = False
            self.result['stock']['4'] = (madrid, bulgaria, '')
            self.run_plan()
            self.assertEqual(self.row['out_of_stock_message'], expected)

    def test_variant_field_requires_all_quantities_zero(self):
        self.db.variants.append(variant('5', 12))
        for row in self.db.variants:
            row[c.ES] = 0
        self.db.variants[1][c.ES] = 4
        self.assertEqual(c.apply_notice(self.db, [1], [c.ES]), 0)
        self.db.write.assert_not_called()
        self.db.variants[1][c.ES] = 0
        self.assertEqual(c.apply_notice(self.db, [1], [c.ES]), 1)
        self.db.write.assert_called_once_with(c.T, [1], {'out_of_stock_message': c.NO_STOCK_MSG})

    def test_skip_conflicting_variants(self):
        self.db.variants.append(variant('5', 12))
        self.result['stock']['5'] = (1, 1, '')
        self.assertEqual(c.prepare(self.db, self.result), ([], ['1']))

    def test_other_brand_archived_and_not_in_excel(self):
        for tid, brand, active in ((2, 3, True), (3, 2, False), (4, 2, True)):
            self.db.templates.append(template(str(tid), id=tid, active=active, product_brand_id=brand))
            self.db.variants.append(variant(str(tid + 10), 30 + tid, tid))
        self.run_plan()
        self.db.write.assert_called_once_with(c.T, [1, 4], {'out_of_stock_message': c.NO_STOCK_MSG})

    def test_remote_context_and_company(self):
        client = Mock(company=8, ctx={'lang':'en_US'})
        db = backend.Backend(client=client)
        client.call.side_effect = [[self.row], [], True]
        self.assertEqual(c.apply_notice(db, [1], []), 1)
        self.assertEqual(client.ctx['lang'], 'es_ES')
        domain = client.call.call_args_list[0].args[2][0]
        for term in (('company_id','in',[False, 8]), ('active','=',True),
                     ('product_brand_id','=',2), ('id','in',[1])):
            self.assertIn(term, domain)
        self.assertEqual(client.call.call_args.args,
                         (c.T,'write',[[1], {'out_of_stock_message': c.NO_STOCK_MSG}]))


if __name__ == '__main__':
    unittest.main(verbosity=2)
