import unittest
from threading import Thread
from types import SimpleNamespace
from xmlrpc.client import Fault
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
    def test_allowed(self):
        for url in ('http://localhost:8070', 'http://127.0.0.1:8069', 'http://[::1]:8071', 'https://example.invalid'):
            self.assertEqual(e.endpoint(url + '/'), url)

    def test_rejected(self):
        for addr in ('localhost.example.org', 'localhost@other.invalid', '127.0.0.1:0',
                     '192.168.1.8:8069', '0.0.0.0', 'localhost:8070/path', 'localhost:99999'):
            with self.assertRaises(e.Issue):
                e.endpoint('http://' + addr)

    def test_deleted_id_read_over_xmlrpc(self):
        def execute(db, uid, password, model, method, args, kwargs):
            if model == 'res.users':
                return [{'company_id': [1, 'Test'], 'company_ids': [1]}]
            if model == 'res.company':
                return [{'currency_id': [1, 'EUR']}]
            if model == 'res.currency':
                return [{'name': 'EUR'}]
            self.assertFalse(kwargs['context']['active_test'])
            if method == 'search_read':
                return []
            self.assertEqual((model, method, args[1]), (e.TEMPLATE, 'read', ['create_date']))
            if args[0] == [100]:
                return []
            raise Fault(4, 'odoo.exceptions.AccessError: confidential')

        with SimpleXMLRPCServer(('127.0.0.1', 0), requestHandler=Handler, logRequests=False) as server:
            server.register_function(lambda *args: 8, 'authenticate')
            server.register_function(execute, 'execute_kw')
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                url = 'http://127.0.0.1:%d' % server.server_address[1]
                client = e.Client(url, 'demo', 'demo', 'demo', 1)
                link = SimpleNamespace(remote_id=100, codes=['744430'], stamp='old')
                self.assertIsNone(e.locate(client, link.codes, link, 'Foco', allow_recreate=True))
                link.remote_id = 101
                with self.assertRaisesRegex(e.Issue, 'AccessError') as caught:
                    e.locate(client, link.codes, link, 'Foco', allow_recreate=True)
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
