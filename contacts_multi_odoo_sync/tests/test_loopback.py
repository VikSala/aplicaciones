import unittest
from threading import Thread
from xmlrpc.server import SimpleXMLRPCServer, SimpleXMLRPCRequestHandler
if __package__:
    from .. import engine as e
else:
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import engine as e


class Handler(SimpleXMLRPCRequestHandler):
    rpc_paths = ('/xmlrpc/2/common', '/xmlrpc/2/object')


class TestLoopback(unittest.TestCase):
    def test_spanish_name_queries_are_independent_of_login(self):
        from unittest.mock import Mock
        client = e.Client.__new__(e.Client)
        client.db, client.uid, client.password = 'demo', 8, 'test'
        client.ctx = {'lang': 'en_US', 'allowed_company_ids': [4]}
        client.cache = {'test': 'English'}
        client.api = Mock()
        client.api.execute_kw.return_value = [{'id': 12, 'code': 'es_ES'}]
        env = {'res.lang': Mock()}
        names = e.name_client(client, env)
        for model in ('res.partner', 'account.payment.term', 'account.fiscal.position', 'product.pricelist', 'res.partner.category'):
            names.find(model, [('name', '=', 'Prueba')], ['id'])
            context = client.api.execute_kw.call_args[0][-1]['context']
            self.assertEqual(context, {'lang': 'es_ES', 'allowed_company_ids': [4]})
        self.assertFalse(names.cache)
        self.assertEqual(client.ctx['lang'], 'en_US')
        self.assertEqual(names.with_language('fr_FR').ctx['lang'], 'fr_FR')
        self.assertEqual(names.ctx['lang'], 'es_ES')

    def test_missing_spanish_stops_before_writing(self):
        from unittest.mock import Mock
        client, lang = Mock(), Mock()
        lang.search.return_value = False
        with self.assertRaisesRegex(e.Issue, 'en origen'):
            e.name_client(client, {'res.lang': lang})
        client.find.assert_not_called()
        lang.search.return_value = True
        client.find.return_value = []
        with self.assertRaisesRegex(e.Issue, 'en destino'):
            e.name_client(client, {'res.lang': lang})
        client.with_language.assert_not_called()
        client.create.assert_not_called()
        client.write.assert_not_called()

    def test_allowed(self):
        for url in ('http://localhost:8070', 'http://127.0.0.1:8069', 'http://[::1]:8071', 'https://example.invalid'):
            self.assertEqual(e.endpoint(url + '/'), url)

    def test_http_remote_bases(self):
        for url in ('http://192.0.2.20:8069', 'http://192.168.1.8:8069', 'http://odoo_destino:8069',
                    'http://odoo-destino:8073', 'http://erp.example.invalid', 'http://[2001:db8::1]:8069'):
            with self.subTest(url=url):
                self.assertEqual(e.endpoint(' ' + url.upper() + '/ '), url)

    def test_remote_http_auth_and_objects(self):
        # Exercise XML-RPC over real HTTP sockets. Redirect the test address only
        # inside this process, leaving the requested host and port unchanged.
        import socket
        from unittest.mock import patch
        dial = socket.create_connection
        hosts, calls = [], []

        class RecordHost(Handler):
            def do_POST(self):
                hosts.append((self.headers['Host'], self.path))
                return super().do_POST()

        def execute(db, uid, password, model, method, args, kwargs):
            self.assertEqual((db, uid, password), ('remote', 8, 'test-only'))
            calls.append(method)
            if method == 'write':
                return True
            return {'res.users': [{'company_id': [1, 'Demo'], 'company_ids': [1]}],
                    'res.company': [{'partner_id': [4, 'Demo'], 'currency_id': [1, 'EUR']}],
                    'res.currency': [{'name': 'EUR'}]}[model]

        with SimpleXMLRPCServer(('127.0.0.1', 0), requestHandler=RecordHost, logRequests=False) as server:
            server.register_function(lambda *args: 8, 'authenticate')
            server.register_function(execute, 'execute_kw')
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                def route(address, *args, **kwargs):
                    self.assertEqual(address, ('192.0.2.20', 8069))
                    return dial(server.server_address, *args, **kwargs)
                with patch.object(socket, 'create_connection', side_effect=route):
                    client = e.Client('http://192.0.2.20:8069/', 'remote', 'demo', 'test-only', 0)
                    client.write('demo', 7, {'name': 'Prueba'})
                self.assertEqual(hosts[0], ('192.0.2.20:8069', '/xmlrpc/2/common'))
                self.assertEqual(hosts[1:], [('192.0.2.20:8069', '/xmlrpc/2/object')] * len(calls))
                self.assertEqual(calls.count('write'), 1)
            finally:
                server.shutdown()
                thread.join()

    def test_fiscal_language_is_scoped_to_one_lookup(self):
        seen = []

        def execute(db, uid, password, model, method, args, kwargs):
            if model == 'res.users':
                return [{'company_id': [2, 'Demo'], 'company_ids': [2]}]
            if model == 'res.company':
                return [{'partner_id': [4, 'Demo']}]
            seen.append((model, kwargs['context'].get('lang'), kwargs['context']['allowed_company_ids']))
            return [{'id': 87}]

        with SimpleXMLRPCServer(('127.0.0.1', 0), requestHandler=Handler, logRequests=False) as server:
            server.register_function(lambda *args: 8, 'authenticate')
            server.register_function(execute, 'execute_kw')
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                client = e.Client('http://127.0.0.1:%s' % server.server_address[1], 'test', 'sync', 'test', 2)
                client.with_language('es_ES').find('account.fiscal.position', [], ['id'])
                client.find(e.PARTNER, [], ['id'])
                self.assertEqual(seen, [('account.fiscal.position', 'es_ES', [2]), (e.PARTNER, None, [2])])
            finally:
                server.shutdown()
                thread.join()

    def test_https_never_falls_back_to_http(self):
        from unittest.mock import patch
        with patch.object(e.Transport, 'single_request', side_effect=e.ssl.SSLError('test')) as tls, \
                patch.object(e.HttpTransport, 'single_request') as plain:
            with self.assertRaises(e.ssl.SSLError):
                e.Client('https://erp.example.invalid', 'remote', 'demo', 'test-only', 0)
            tls.assert_called_once()
            plain.assert_not_called()

    def test_rejected(self):
        for addr in ('localhost@other.invalid', '127.0.0.1:0', 'example.invalid:', 'example.invalid?db=1',
                     'odoo:8069#x', 'odoo:8069/web', '0.0.0.0', 'localhost:8070/path', 'localhost:99999',
                     '[::]', '[::1]wrong', 'user:pass@odoo:8069', 'a..b', '1.2.3.400', 'a b', 'a\nb'):
            with self.assertRaises(e.Issue):
                e.endpoint('http://' + addr)

    def test_contact_xmlrpc_html_and_fault(self):
        try:
            from markupsafe import Markup
        except ImportError:
            class Markup(str):
                pass
        calls = []
        def execute(db, uid, password, model, method, args, kwargs):
            if model == 'res.users':
                return [{'company_id': [1, 'Demo'], 'company_ids': [1]}]
            if model == 'res.company':
                return [{'partner_id': [4, 'Demo']}]
            calls.append(method)
            if method == 'create':
                self.assertEqual(args[0]['comment'], '<p>Ámbar &amp; luz</p>')
                self.assertEqual(args[0]['category_id'], [[6, 0, [1]]])
                return 100
            if 'phone' in args[1]:
                raise e.rpc.Fault(2, 'ValueError: Wrong value for res.partner.phone: private')
            self.assertEqual(args[1]['comment'], '<p>Nuevo</p>')
            return True

        with SimpleXMLRPCServer(('127.0.0.1', 0), requestHandler=Handler, logRequests=False) as server:
            server.register_function(lambda *args: 8, 'authenticate')
            server.register_function(execute, 'execute_kw')
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                url = 'http://127.0.0.1:%d' % server.server_address[1]
                client = e.Client(url, 'demo', 'demo', 'demo-only', 1)
                vals = dict(comment=Markup('<p>Ámbar &amp; luz</p>'), category_id=[[6, 0, [1]]])
                e.push(client, e.PARTNER, vals, True)
                self.assertFalse(calls)
                rid = e.push(client, e.PARTNER, vals, False)
                self.assertEqual(rid, 100)
                e.push(client, e.PARTNER, dict(comment=Markup('<p>Nuevo</p>')), False, rid)
                with self.assertRaises(e.Issue) as caught:
                    e.push(client, e.PARTNER, dict(phone='private', name='secret'), False, rid)
                self.assertIn('Campo indicado por Odoo: phone', str(caught.exception))
                self.assertNotIn('private', str(caught.exception))
                self.assertNotIn('secret', str(caught.exception))
                self.assertEqual(calls, ['create', 'write', 'write'])
            finally:
                server.shutdown()
                thread.join()

    def test_contact_read_by_id(self):
        def execute(db, uid, password, model, method, args, kwargs):
            if model == 'res.users':
                return [{'company_id': [1, 'Demo'], 'company_ids': [1]}]
            if model == 'res.company':
                return [{'partner_id': [4, 'Demo']}]
            self.assertFalse(kwargs['context']['active_test'])
            self.assertEqual((model, method, args[1]), (e.PARTNER, 'read', ['create_date']))
            if args[0] == [100]:
                return []
            if args[0] == [101]:
                return [{'id': 101, 'create_date': '2026-01-01'}]
            raise e.rpc.Fault(2, 'odoo.exceptions.AccessError: confidential')

        with SimpleXMLRPCServer(('127.0.0.1', 0), requestHandler=Handler, logRequests=False) as server:
            server.register_function(lambda *args: 8, 'authenticate')
            server.register_function(execute, 'execute_kw')
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                url = 'http://127.0.0.1:%d' % server.server_address[1]
                client = e.Client(url, 'demo', 'demo', 'demo', 1)
                e.confirm_deleted_contact(client, 100)
                with self.assertRaisesRegex(e.Issue, 'contradictorias'):
                    e.confirm_deleted_contact(client, 101)
                with self.assertRaisesRegex(e.Issue, 'AccessError') as caught:
                    e.confirm_deleted_contact(client, 102)
                self.assertNotIn('confidential', str(caught.exception))
            finally:
                server.shutdown()
                thread.join()

    def test_local_rpc(self):
        password = '  Demo ñ <&> / +  '
        def authenticate(db, login, supplied, context):
            if (db, login, supplied, context) == ('demo', 'demo', password, {}):
                return 8
            return False

        def execute(db, uid, supplied, model, method, args, kwargs):
            self.assertEqual((db, uid, supplied), ('demo', 8, password))
            if method == 'write':
                return True
            return {'res.users': [{'company_id':[1,'Demo'], 'company_ids':[1]}],
                    'res.company': [{'partner_id':[4,'Demo'], 'currency_id':[1,'EUR']}],
                    'res.currency':[{'name':'EUR'}], 'demo':[{'id':7}]}[model]
        with SimpleXMLRPCServer(('127.0.0.1', 0), requestHandler=Handler, logRequests=False) as server:
            server.register_function(authenticate, 'authenticate')
            server.register_function(execute, 'execute_kw')
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                for host in ('localhost', '127.0.0.1'):
                    url = 'http://%s:%d' % (host, server.server_address[1])
                    client = e.Client(url, 'demo', 'demo', password, 0)
                    self.assertEqual(client.one('demo', 7, ['id']), {'id': 7})
                    client.write('demo', 7, {'name': 'Prueba'})
                    with self.assertRaisesRegex(e.Issue, 'rechazado') as rejected:
                        e.Client(url, 'demo', 'demo', 'invalid-demo', 0)
                    self.assertNotIn('invalid-demo', str(rejected.exception))
                    with self.assertRaisesRegex(e.Issue, 'Falta la contraseña'):
                        e.Client(url, 'demo', 'demo', False, 0)
            finally:
                server.shutdown()
                thread.join()


if __name__ == '__main__':
    unittest.main()
