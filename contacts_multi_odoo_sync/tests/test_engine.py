"""Run without Odoo using python tests/test_engine.py."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from xmlrpc.client import Fault

if __package__:
    from .. import engine as e
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import engine as e


def contact(rid=9, **kw):
    return dict(dict(id=rid, ref=False, name='Ejemplo', vat='ES123', email='a@example.invalid',
                     parent_id=False, type='contact', is_company=True, active=True,
                     company_id=False, user_ids=[], create_date='2026-01-03', child_ids=[]), **kw)


class Fake:
    company = 1
    companies = {1}

    def __init__(self, *rows):
        self.rows = {e.PARTNER: list(rows), e.BANK: []}
        self.ops = []
        self.failure = None

    def fields(self, model):
        return {k: {} for k in ('acc_number', 'active', 'allow_out_payment', 'create_date')}

    def find(self, model, domain, fields, limit=2):
        def test(row):
            for key, op, val in domain:
                actual = row.get(key, False)
                if op == '=ilike':
                    if (actual or '').lower() != val.replace(chr(92), '').lower():
                        return False
                elif actual != val:
                    return False
            return True
        return [r.copy() for r in self.rows[model] if test(r)][:limit or None]

    def one(self, model, rid, fields):
        return next(iter(self.find(model, [('id', '=', rid)], fields)), None)

    def call(self, model, method, args):
        if method == 'read':
            assert model == e.PARTNER and args[1] == ['create_date']
            if self.failure:
                raise self.failure
            return [dict(id=r['id'], create_date=r['create_date']) for r in self.rows[model]
                    if r['id'] in args[0]]
        self.ops.append(method)
        if self.failure:
            raise self.failure
        assert method == 'unlink'
        self.rows[model] = [r for r in self.rows[model] if r['id'] not in args[0]]
        return True

    def write(self, model, rid, vals):
        if vals:
            self.ops.append(('write', rid, vals))
            next(r for r in self.rows[model] if r['id'] == rid).update(vals)

    def create(self, model, vals):
        self.ops.append(('create', vals))
        rid = len(self.rows[model]) + 100
        self.rows[model].append(dict(dict(id=rid, active=True, create_date='2026-04-04',
                                         allow_out_payment=False), **vals))
        return rid


class TestEngine(unittest.TestCase):
    def test_https(self):
        self.assertEqual(e.endpoint('https://Example.invalid:8069/'), 'https://example.invalid:8069')
        for s in ('http://a','https://a:q@b','https://a/path','https://a?q',
                  'https://a:0', 'https://a:80000', 'https://a b'):
            with self.assertRaises(e.Issue):
                e.endpoint(s)

    def test_legacy(self):
        old = contact(ref='ORIGEN_7', vat=False, name='Antes')
        self.assertEqual(e.match(Fake(old), 7, 'SYNC_A_7', contact(), True), old)

    def test_new_ref_replay(self):
        old = contact(ref='SYNC_A_7', vat=False, email=False)
        self.assertEqual(e.match(Fake(old), 7, 'SYNC_A_7', contact(), False), old)

    def test_new(self):
        self.assertIsNone(e.match(Fake(), 7, 'SYNC_X', contact(), True))

    def test_tax_match(self):
        self.assertEqual(e.match(Fake(contact()), 3, 'X', contact(name='Nuevo'), True)['id'], 9)

    def test_ambiguous(self):
        for rows in [(contact(), contact(11)), (contact(vat='A'), contact(11, email=False)),
                     (contact(vat=False, name='Otro'),), (contact(email=False, vat='ES999'),),
                     (contact(ref='ORIGEN_90'),)]:
            remote = Fake(*rows)
            with self.assertRaises(e.Issue):
                e.match(remote, 3, 'X', contact(), True)
            self.assertFalse(remote.ops)

    def test_duplicate_vat_different_names(self):
        remote = Fake(contact(3, name='Otra'), contact(5, name='EJEMPLO'))
        self.assertEqual(e.match(remote, 7, 'X', contact(), False)['id'], 5)
        self.assertFalse(remote.ops)

    def test_name_without_vat(self):
        for source, dest in [(False, 'ES789'), ('ES123', False), (False, False)]:
            remote = Fake(contact(email=False, vat=dest))
            self.assertEqual(e.match(remote, 3, 'X', contact(vat=source, email=False), False)['id'], 9)

    def test_name_repeated_single_vat_match(self):
        remote = Fake(contact(3, vat='ES999'), contact(7))
        self.assertEqual(e.match(remote, 3, 'X', contact(), True)['id'], 7)

    def test_name_vat_conflicts(self):
        for rows in [(contact(3, name='Otra'), contact(7, vat=False)),
                     (contact(3, name='Una'), contact(7, name='Otra')),
                     (contact(3, name='Una', email='otro'), contact(7, email=False), contact(8, vat='ES4', name='Dos')),
                     (contact(3, user_ids=[2]), contact(7, name='Otra')),
                     (contact(3, is_company=False), contact(7, name='Otra'))]:
            remote = Fake(*rows)
            with self.assertRaises(e.Issue):
                e.match(remote, 3, 'X', contact(), True)
            self.assertFalse(remote.ops)

    def test_children_use_only_their_own_parent(self):
        remote = Fake(contact(2, parent_id=10), contact(7, parent_id=11))
        self.assertEqual(e.match(remote, 3, 'X', contact(parent_id=11), True)['id'], 7)

    def test_literal_names(self):
        self.assertEqual(e.literal_pattern('A%_'), 'A' + chr(92) + '%' + chr(92) + '_')
        row = contact(name='Marca 100%_A', vat=False, email=False)
        self.assertEqual(e.match(Fake(row), 3, 'X', row, True)['id'], 9)

    def test_match_beyond_first_page(self):
        rows = [contact(i, name='Otra') for i in range(10, 25)]
        rows += [contact(i, vat='ES456') for i in range(25, 40)]
        self.assertEqual(e.match(Fake(*rows, contact(41)), 3, 'X', contact(), True)['id'], 41)

    def test_related_and_false(self):
        self.assertEqual(e.diff({'country_id': 2, 'mobile': False, 'active': False},
                               {'country_id': [2, 'España'], 'mobile': '123', 'active': True}),
                         {'mobile': False, 'active': False})

    def test_vat_children(self):
        self.assertIsNone(e.match(Fake(contact()), 7, 'X', contact(parent_id=10), True))

    def test_delete_verified(self):
        client = Fake(contact())
        self.assertEqual(e.remove(client, 9, '2026-01-03')[0], 'delete')
        self.assertEqual(client.ops, ['unlink'])

    def test_delete_denied(self):
        remote = Fake(contact())
        remote.failure = Fault(1, 'AccessError')
        self.assertEqual(e.remove(remote, 9, '2026-01-03')[0], 'archive')
        self.assertFalse(remote.rows[e.PARTNER][0]['active'])

    def test_children(self):
        remote = Fake(contact(child_ids=[23]))
        self.assertEqual(e.remove(remote, 9, '2026-01-03')[0], 'archive')
        self.assertNotIn('unlink', remote.ops)

    def test_delete_preview(self):
        remote = Fake(contact())
        e.remove(remote, 9, '2026-01-03', True)
        self.assertFalse(remote.ops)

    def test_protected(self):
        for row in (contact(1), contact(user_ids=[2]), contact(type='private'),
                    contact(company_id=[2, 'B']), contact(create_date='changed')):
            remote = Fake(row)
            with self.assertRaises(e.Issue):
                e.remove(remote, row['id'], '2026-01-03')
            self.assertFalse(remote.ops)

    def test_timeout(self):
        remote = Fake(contact())
        remote.failure = TimeoutError()
        with self.assertRaises(TimeoutError):
            e.remove(remote, 9, '2026-01-03')
        self.assertEqual(remote.ops, ['unlink'])

    def test_bank_numbers(self):
        remote = Fake()
        links, changes = e.reconcile_banks(remote, 9, ['ES 123'], {})
        self.assertEqual(len(changes), 1)
        self.assertNotIn('ES123', str(links))
        self.assertFalse(e.reconcile_banks(remote, 9, ['es123'], links)[1])
        new, changes = e.reconcile_banks(remote, 9, ['ES 234'], links)
        self.assertEqual(len(changes), 2)
        self.assertNotEqual(new, links)
        self.assertFalse(remote.rows[e.BANK][0]['active'])
        self.assertTrue(remote.rows[e.BANK][1]['active'])

    def test_bank_external(self):
        remote = Fake()
        e.reconcile_banks(remote, 9, ['ES 123'], {})
        remote.ops.clear()
        e.reconcile_banks(remote, 9, [], {})
        self.assertFalse(remote.ops)

    def test_bank_protected(self):
        remote = Fake()
        links, _ = e.reconcile_banks(remote, 9, ['ES 123'], {})
        for updates in ({'allow_out_payment': True}, {'acc_number': 'changed'}):
            remote.rows[e.BANK][0].update(updates)
            remote.ops.clear()
            with self.assertRaises(e.Issue):
                e.reconcile_banks(remote, 9, ['ES 124'], links)
            self.assertFalse(remote.ops)

    def test_bank_preview(self):
        remote = Fake()
        e.reconcile_banks(remote, 9, ['ES 123'], {}, True)
        self.assertFalse(remote.ops)

    def test_no_secret(self):
        for exc in (Fault(4, 'AccessError: secret'), RuntimeError('secret'), OSError('secret')):
            self.assertNotIn('secret', e.error_text(exc))

    def test_xmlrpc(self):
        with patch.object(e.rpc, 'ServerProxy') as proxy:
            common, api = proxy.return_value, proxy.return_value
            common.authenticate.return_value = 5
            api.execute_kw.side_effect = [[{'company_id': [1, 'A'], 'company_ids': [1]}],
                                          [{'partner_id': [99, 'Company']}], [contact()], True]
            client = e.Client('https://example.invalid', 'testdb', 'sync', 'test-key', 0)
            self.assertEqual(client.companies, {99})
            e.remove(client, 9, '2026-01-03')
            args = api.execute_kw.call_args.args
            self.assertEqual(args[3:6], (e.PARTNER, 'unlink', [[9]]))
            self.assertTrue(args[6]['context']['tracking_disable'])
            self.assertFalse(args[6]['context']['active_test'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
