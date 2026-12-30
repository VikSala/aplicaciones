"""Run job phases outside Odoo on purely simulated databases."""
from pathlib import Path
import base64
import sys
import types
import unittest
from unittest.mock import patch, Mock
from io import BytesIO

if __name__ != '__main__':
    raise ImportError('Ejecute este archivo directamente con Python.')

from test_process import Demo, docs, w, c, rpc, load_workbook, local
from types import SimpleNamespace as NS

models = types.ModuleType('mock_ocu.models')
models.__path__ = [str(Path(__file__).resolve().parents[1] / 'models')]
sys.modules[models.__name__] = models
sys.modules['mock_ocu.models.configuration'] = NS(CRON='fake', MANAGER='manager')
sys.modules['odoo'] = NS(api=NS(model=lambda f:f), fields=Mock(), models=NS(Model=object))
sys.modules['odoo.exceptions'] = NS(AccessError=PermissionError, UserError=ValueError)
from mock_ocu.models.job import Job


class Lines(list):
    def filtered(self, predicate):
        return Lines(filter(predicate, self))

    def __or__(self, other):
        return Lines(list(self) + list(other))

    def __getattr__(self, key):
        assert len(self) == 1
        return getattr(self[0], key)


class Config:
    def __init__(self):
        self.documents = docs()
        self.connection_ids = Lines()
        self.state = 'queued'

    def add(self, role, number, url=None):
        self.connection_ids.append(NS(role=role, id=number, name=role+str(number), db='db'+str(number),
                                      url=('https://test%d.invalid' % number) if url is None else url,
                                      remote_company=2 if role=='legacy' else 1, enabled=True))

    def _documents(self):
        return self.documents

    def _status(self, **vals):
        vars(self).update(vals)


class Run(Job):
    def __init__(self):
        self.config_id = Config()
        self.env = Environment()
        self.work = []
        self.position = self.offset = 0
        self.image = None
        self.backends = {}
        for cid in range(5):
            db = Demo()
            db.company = 2 if cid == 2 else 1
            db.stock = Mock(return_value=local() if cid != 2 else {'001':5, '2':6})
            if cid == 2:
                db.write = Mock(side_effect=AssertionError('Odoo 16 es de solo lectura'))
            db.variants[0]['default_code'] = '001'
            self.backends[cid] = db

    def _load_image(self, cfg):
        return base64.b64encode(b'test image')

    def _db(self, cfg, cid):
        return self.backends[cid]

    def write(self, vals):
        vars(self).update(vals)

    def prepare_all(self):
        cfg = self.config_id
        self._source(cfg)
        while cfg.state == 'preparing':
            self._prepare(cfg)

    def apply_all(self):
        while self.config_id.state == 'running':
            self._apply(self.config_id)
        assert self.config_id.state == 'done'


class Environment:
    cr = NS(dbname='current')

    def __getitem__(self, name):
        assert name == 'ir.config_parameter'
        return NS(get_param=lambda *a:'https://local.invalid')


class Workflow(unittest.TestCase):
    def setUp(self):
        self.job = Run()
        self.db = self.job.backends
        self.config = self.job.config_id

    def test_message_uses_each_database_stock_and_excludes_legacy(self):
        for cid, role in [(2,'legacy'), (3,'target'), (4,'target')]:
            self.config.add(role, cid)
        for db in self.db.values():
            db.variants[0]['default_code'] = '7'
            db.templates[0].update(name='Foco', product_brand_id=[2, 'Marca'],
                                   out_of_stock_message=c.MSG_BULGARIA)
        self.db[3].templates[0]['qty_available'] = 2
        self.job.prepare_all()
        self.job.apply_all()
        for cid in (0,4):
            self.assertEqual(self.db[cid].templates[0]['out_of_stock_message'], c.NO_STOCK_MSG)
        self.assertEqual(self.db[3].templates[0]['out_of_stock_message'], c.MSG_BULGARIA)
        self.db[2].write.assert_not_called()
        self.assertEqual(self.config.summary.count('Avisos de falta de stock actualizados · 1.'), 2)

    def test_notice_keeps_vz_message(self):
        self.db[0].variants[0]['default_code'] = '4'
        self.db[0].templates[0].update(product_brand_id=[2, 'Marca'])
        self.job.prepare_all()
        self.job.apply_all()
        self.assertEqual(self.db[0].templates[0]['out_of_stock_message'], c.OUT_OF_STOCK_MSG)

    def test_notice_batches_resume_and_keep_count(self):
        db = self.db[0]
        db.variants[0]['default_code'] = '7'
        db.templates[0].update(product_brand_id=2, name='Luz')
        db.templates.extend(dict(db.templates[0], id=i) for i in range(2, 252))
        self.job.prepare_all()
        self.assertEqual([len(a['ids']) for a in self.job.work[0]['plan']], [250,1])
        with patch('mock_ocu.models.job.time.monotonic', side_effect=[0, 13]):
            self.assertFalse(self.job._apply(self.config))
        self.assertEqual(self.job.offset, 1)
        self.assertEqual(self.job.work[0]['notices'], 250)
        self.job.apply_all()
        self.assertIn('Avisos de falta de stock actualizados · 251.', self.config.summary)
        self.assertTrue(all(t['out_of_stock_message']==c.NO_STOCK_MSG for t in db.templates))

    def test_local_ose_16_two_targets(self):
        for i,role in enumerate(('legacy','target','target'), 2):
            self.config.add(role, i)
        self.job.prepare_all()
        for db in self.db.values():
            self.assertEqual(db.templates[0][c.LOCAL], 0)
        self.job.apply_all()
        self.assertEqual(self.config.result_name, 'Excel_Base.xlsx')
        book = load_workbook(BytesIO(base64.b64decode(self.config.result)))
        self.assertEqual(book['Odoo']['B2'].value, 5)
        book.close()
        for i in [0,3,4]:
            self.assertEqual(self.db[i].templates[0][c.LOCAL], 5)
            self.assertEqual(self.db[i].templates[0][c.ES], 2)
        self.db[0].stock.assert_called_once_with('OSE')
        self.db[1].stock.assert_not_called()
        for i in [3,4]:
            self.db[i].stock.assert_not_called()
        self.assertEqual([item['cid'] for item in self.job.work], [0,3,4])
        self.db[2].stock.assert_called_once()
        self.db[2].write.assert_not_called()

    def test_copy_saved_value_instead_of_calculation(self):
        self.config.add('legacy', 2)
        self.config.add('target', 3)
        self.config.add('target', 4)
        self.db[0].stock.return_value = {'001': 25}
        self.db[2].stock.return_value = {'001': 15}
        self.db[3].templates[0][c.LOCAL] = 40
        self.job.prepare_all()
        self.job._apply(self.config)
        self.assertEqual(self.db[0].templates[0][c.LOCAL], 40)
        # Simulate a server-side adjustment after the local write.
        self.db[0].templates[0][c.LOCAL] = 38
        self.job.apply_all()
        for i in (3, 4):
            self.assertEqual(self.db[i].templates[0][c.LOCAL], 38)
            self.db[i].stock.assert_not_called()
        self.db[2].stock.assert_called_once()

    def test_copy_verified_zero(self):
        self.config.add('target', 3)
        self.db[0].stock.return_value = {'001': 0}
        self.db[3].templates[0][c.LOCAL] = 19
        self.job.prepare_all()
        self.job.apply_all()
        self.assertEqual(self.db[3].templates[0][c.LOCAL], 0)
        self.assertIn('Stock Alicante leído de OSE', self.config.summary)
        self.assertNotIn('diferencias', self.config.summary)

    def test_failed_readback_blocks_all_destinations(self):
        self.config.add('target', 3)
        self.config.add('target', 4)
        self.job.prepare_all()
        self.job._apply(self.config)
        self.db[0].find = Mock(return_value=[])
        with self.assertRaisesRegex(rpc.Issue, 'Stock Alicante'):
            self.job.apply_all()
        for i in (3, 4):
            self.assertEqual(self.db[i].templates[0][c.ES], 0)

    def test_blank_16_local_ose(self):
        self.config.add('legacy',2,url='')
        self.db[0].stock.return_value['001'] = 7
        self.job.prepare_all()
        self.job.apply_all()
        self.assertEqual(self.db[0].templates[0][c.LOCAL], 7)
        self.db[2].stock.assert_not_called()

    def test_16_no_eligible_references_keeps_ose(self):
        self.config.add('legacy',2)
        self.db[0].stock.return_value['001'] = 7
        self.db[2].stock.return_value = {}
        self.job.prepare_all()
        self.job.apply_all()
        self.db[2].stock.assert_called_once()
        self.assertIn('0 referencias activas con stock positivo', self.config.summary)
        self.assertEqual(self.db[0].templates[0][c.LOCAL], 7)
        book = load_workbook(BytesIO(base64.b64decode(self.config.result)))
        self.assertEqual(book['Odoo']['B2'].value, 7)
        book.close()

    def test_16_error_blocks_writes(self):
        self.config.add('legacy',2)
        self.db[2].stock.side_effect = TimeoutError()
        with self.assertRaisesRegex(rpc.Issue, 'Odoo 16'):
            self.job.prepare_all()
        self.assertEqual(self.db[0].templates[0][c.ES], 0)

    def test_bad_target_blocks_writes(self):
        self.config.add('target',3)
        self.db[3].require = Mock(side_effect=rpc.Issue('Campo ausente'))
        with self.assertRaisesRegex(rpc.Issue, 'target3.*Campo ausente'):
            self.job.prepare_all()
        self.assertEqual(self.db[0].templates[0][c.ES], 0)

    def test_missing_image_preflight(self):
        self.db[0].variants[0]['default_code']='4'
        self.job._load_image=Mock(side_effect=rpc.Issue('Falta 433695'))
        with self.assertRaisesRegex(rpc.Issue, '433695'):
            self.job.prepare_all()
        self.assertEqual(len(self.db[0].images), 1)

    def test_new_vz(self):
        self.db[0].variants[0]['default_code']='4'
        self.job.prepare_all()
        self.job.apply_all()
        self.assertEqual(self.db[0].templates[0]['x_icono8'], base64.b64encode(b'test image').decode())
        self.assertEqual(len(self.db[0].images), 2)

    def test_duplicate_destinations(self):
        self.config.add('target', 3)
        self.config.add('target', 3)
        with self.assertRaisesRegex(rpc.Issue, 'repetidos'):
            self.job.prepare_all()

    def test_16_cannot_be_a_target(self):
        self.config.add('legacy',2)
        self.config.add('target',2)
        with self.assertRaisesRegex(rpc.Issue, 'solo lectura'):
            self.job.prepare_all()

    def test_changed_remote_company(self):
        self.config.add('target', 3)
        self.job.prepare_all()
        self.db[3].company = 55
        with self.assertRaisesRegex(rpc.Issue, 'compañía'):
            self.job.apply_all()
        self.assertEqual(self.db[3].templates[0][c.ES], 0)


unittest.main(verbosity=2)
