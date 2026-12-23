"""Block C: monetary scope, line filters, period comparisons, ACL-bound catalog."""
from datetime import date
import pytest
from app.metrics import ecommerce
from app.temporal import period_metrics
from app.odoo import OdooReader, OdooError
from tests.test_api import client, register, add_source, add_card, header


class Source:
    data = {
        'sale.order': [
            {'id': 1, 'state': 'sale', 'is_ecommerce': True, 'date_order': '2026-10-05',
             'currency_id': [1, 'EUR'], 'amount_untaxed': 300},
            {'id': 2, 'state': 'sale', 'is_ecommerce': False, 'date_order': '2026-10-06',
             'currency_id': [2, 'USD'], 'amount_untaxed': 90},
            {'id': 3, 'state': 'draft', 'is_ecommerce': True, 'date_order': '2026-10-06',
             'currency_id': [1, 'EUR'], 'amount_untaxed': 200},
        ],
        'sale.order.line': [
            {'id': 11, 'order_id': [1, 'PV1'], 'product_id': [11, 'LED'], 'product_uom_qty': 2,
             'price_subtotal': 250, 'product_uom': [1, 'Unidades'], 'display_type': False},
            {'id': 12, 'order_id': [1, 'PV1'], 'product_id': [22, 'Cable'], 'product_uom_qty': 3,
             'price_subtotal': 50, 'product_uom': [1, 'Unidades'], 'display_type': False},
            {'id': 13, 'order_id': [2, 'PV2'], 'product_id': [11, 'LED'], 'product_uom_qty': 5,
             'price_subtotal': 90, 'product_uom': [1, 'Unidades'], 'display_type': False},
            {'id': 14, 'order_id': [3, 'PV3'], 'product_id': [11, 'LED'], 'product_uom_qty': 10,
             'price_subtotal': 200, 'product_uom': [1, 'Unidades'], 'display_type': False},
        ],
        'product.product': [
            {'id': 11, 'display_name': 'Tira LED', 'product_tmpl_id': [111, 'LED']},
            {'id': 22, 'display_name': 'Cable', 'product_tmpl_id': [222, 'Cable']},
        ],
        'product.template': [
            {'id': 111, 'categ_id': [101, 'Tiras']}, {'id': 222, 'categ_id': [102, 'Cables']},
        ],
        'product.category': [
            {'id': 101, 'complete_name': 'Iluminación / Tiras'},
            {'id': 102, 'complete_name': 'Accesorios / Cables'},
        ],
        'res.currency': [{'id': 1, 'symbol': '€', 'name': 'EUR'}, {'id': 2, 'symbol': '$', 'name': 'USD'}],
        'account.move': [
            {'id': 21, 'move_type': 'out_invoice', 'state': 'posted', 'invoice_date': '2026-10-05',
             'currency_id': [1, 'EUR'], 'amount_total': 400, 'payment_state': 'paid'},
            {'id': 22, 'move_type': 'out_refund', 'state': 'posted', 'invoice_date': '2026-10-06',
             'currency_id': [1, 'EUR'], 'amount_total': 25, 'payment_state': 'not_paid'},
            {'id': 23, 'move_type': 'out_invoice', 'state': 'posted', 'invoice_date': '2026-10-06',
             'currency_id': [2, 'USD'], 'amount_total': 100, 'payment_state': 'partial'},
        ]
    }

    def __init__(self, fail=None, incomplete=None):
        self.fail, self.incomplete = fail, incomplete

    def rows(self, model, fields, domain=None, company_id=None, archived=False):
        if model == self.fail:
            raise OdooError('Sin acceso')
        if model == 'product.category' and domain and domain[0][1] == 'child_of':
            return ([{'id': 101}] if domain[0][2] == 100 else [{'id': domain[0][2]}]), True
        return self.data.get(model, []), model != self.incomplete


def test_product_filter_changes_sale_order_values_not_company_finance():
    data = ecommerce(Source(), options={'product_id': 11})
    cards = {item['code']: item['value'] for item in data['cards']}
    assert cards['web_confirmed'] == 1
    assert cards['manual_confirmed'] == 1
    assert cards['order_value_web_1'] == 250  # NOT 300 header
    assert cards['order_value_manual_2'] == 90
    assert cards['units_ordered'] == 7
    assert cards['average_ticket_1'] == 250
    assert data['commerce']['top_products'] == [{'id': 11, 'name': 'Tira LED', 'units': 7.0, 'orders': 2}]
    finance = data['commerce']['finance']['by_currency']
    assert finance[0]['invoiced'] == 400 and finance[0]['refunded'] == 25
    assert finance[0]['paid_count'] == 1 and finance[1]['invoiced'] == 100
    assert not any('cobrado' in item['code'] for item in data['cards'])
    assert data['commerce']['filter_product_id'] == 11


def test_category_filter_includes_descendants_and_splits_currency():
    data = ecommerce(Source(), options={'category_id': 100})
    codes = {item['code']: item['value'] for item in data['cards']}
    assert codes['order_value_web_1'] == 250
    assert 'order_value_manual_2' in codes
    assert data['commerce']['top_categories'][0]['name'] == 'Iluminación / Tiras'
    assert len(data['commerce']['finance']['by_currency']) == 2
    response = period_metrics(data, date(2026, 10, 1), date(2026, 10, 9), channel='all')
    assert response['current']['units'] == 7
    assert response['current']['finance']['by_currency'][0]['refunded'] == 25
    web = period_metrics(data, date(2026, 10, 1), date(2026, 10, 9), channel='web')
    assert web['current']['units'] == 2
    assert 'finance' not in web['current']  # Not attributable to web


def test_category_permission_error_never_silently_counts_zero():
    with pytest.raises(OdooError):
        ecommerce(Source(fail='product.template'), options={'category_id': 101})
    with pytest.raises(OdooError):
        ecommerce(Source(incomplete='sale.order.line'), options={'product_id': 11})


def test_invoice_denial_is_unavailable_not_zero():
    data = ecommerce(Source(fail='account.move'))
    assert not data['commerce']['finance']['available']
    assert data['commerce']['finance']['reason']
    incomplete = ecommerce(Source(incomplete='account.move'))
    assert not incomplete['commerce']['finance']['available']
    assert incomplete['commerce']['finance']['by_currency'] == []


def test_ecommerce_options_validate_company_and_model():
    reader = OdooReader.__new__(OdooReader)
    reader.uid = 12
    reader.company_ids = {3, 7}
    reader.default_company_id = 3
    calls = []
    def execute(model, method, args, kwargs):
        calls.append((model, method, args, kwargs))
        return [{'id': 11, 'display_name': 'LED'}]
    reader._execute = execute
    assert reader.ecommerce_options('products', 'LED', 7)['items'][0]['name'] == 'LED'
    assert calls[0][0] == 'product.product'
    assert calls[0][3]['context']['allowed_company_ids'] == [7]
    assert ('company_id', '=', 7) in calls[0][2][0]
    with pytest.raises(OdooError):
        reader.ecommerce_options('categories', 'LED', 6)
    with pytest.raises(OdooError):
        reader.ecommerce_options('arbitrary_model', 'LED', 7)
    with pytest.raises(OdooError):
        reader.ecommerce_options('products', 'a' * 100, 7)


def test_ecommerce_card_filters_validate_and_remain_private(client):
    token = register(client, 'block-c-owner')
    source = add_source(client, token)
    control = add_card(client, token, source, options={'product_id': 11, 'category_id': 101})
    assert client.get('/api/v1/controls').json()[0]['options'] == {'product_id': 11, 'category_id': 101}
    for bad in ({'product_id': '11'}, {'category_id': 0}, {'employee_id': 10}):
        assert client.patch(f'/api/v1/controls/{control}', headers=header(token), json={'options': bad}).status_code in (400, 422)
    register(client, 'block-c-intruder')
    assert client.get(f'/api/v1/odoo-connections/{source}/ecommerce-options?model=products').status_code == 404
    assert client.get(f'/api/v1/controls/{control}/metrics').status_code == 404


def test_channel_views_apply_to_kpis_rankings_ticket_and_monthly_series():
    data = ecommerce(Source())
    views = data['commerce']['channel_views']
    manual = views['manual']
    web = views['web']
    all_view = views['all']
    manual_cards = {c['code']: c['value'] for c in manual['cards']}
    web_cards = {c['code']: c['value'] for c in web['cards']}
    all_cards = {c['code']: c['value'] for c in all_view['cards']}
    assert manual_cards['manual_confirmed'] == 1
    assert web_cards['web_confirmed'] == 1
    assert manual_cards['units_ordered'] == 5
    assert web_cards['units_ordered'] == 5
    assert all_cards['units_ordered'] == 10
    assert manual_cards['average_ticket_2'] == 90
    assert web_cards['average_ticket_1'] == 300
    assert manual['top_products'] == [{'id': 11, 'name': 'Tira LED', 'units': 5, 'orders': 1}]
    assert web['top_products'][0]['name'] == 'Cable' and web['top_products'][0]['units'] == 3
    assert sum(m['manual'] for m in manual['series']) == 1
    assert sum(m['web'] for m in manual['series']) == 0
    assert sum(m['web'] for m in web['series']) == 1
    assert sum(m['manual'] for m in web['series']) == 0
    # Period snapshots retain channels so the UI can switch without a new Odoo call.
    assert period_metrics(data, date(2026, 10, 1), date(2026, 10, 9), channel='manual')['current']['totals']['confirmed'] == 1
    assert period_metrics(data, date(2026, 10, 1), date(2026, 10, 9), channel='web')['current']['totals']['confirmed'] == 1


def test_odoo_with_website_field_classifies_orders_without_is_ecommerce():
    class WebsiteSource(Source):
        def fields(self, model):
            return {'website_id': {'type': 'many2one'}, 'state': {'type': 'selection'}}
        def rows(self, model, fields, domain=None, company_id=None, archived=False):
            rows, complete = super().rows(model, fields, domain, company_id, archived)
            if model == 'sale.order':
                rows = [{**{k: v for k, v in row.items() if k != 'is_ecommerce'},
                        'website_id': [3, 'Web'] if row['id'] in (1, 3) else False} for row in rows]
            return rows, complete
    result = ecommerce(WebsiteSource())
    assert result['commerce']['channel_field'] == 'website_id'
    assert {k['code']: k['value'] for k in result['commerce']['channel_views']['manual']['cards']}['manual_confirmed'] == 1


def test_odoo_without_web_modules_treats_existing_orders_as_manual():
    class OnlySales(Source):
        def fields(self, model):
            return {'state': {'type': 'selection'}}
    result = ecommerce(OnlySales())
    assert result['commerce']['channel_field'] is None
    assert {k['code']: k['value'] for k in result['commerce']['channel_views']['manual']['cards']}['manual_confirmed'] == 2
    assert not result['commerce']['channel_views']['web']['top_products']
    assert any('clasificados como manuales' in text for text in result['warnings'])


def test_old_archived_products_are_resolved_in_sales_rankings():
    class RecordArchives(Source):
        def __init__(self):
            self.calls = []
            super().__init__()
        def rows(self, model, fields, domain=None, company_id=None, archived=False):
            self.calls.append((model, archived))
            return super().rows(model, fields, domain, company_id, archived)
    source = RecordArchives()
    result = ecommerce(source)
    assert result['commerce']['lines_available']
    assert ('product.product', True) in source.calls
    assert ('product.template', True) in source.calls
    assert ('product.category', True) in source.calls


def test_channel_csv_export_contains_only_selected_channel_and_units():
    from app.export import make_csv
    from fastapi import HTTPException
    data = ecommerce(Source())
    manual = make_csv(data, None, 'ctrl', channel='manual').body.decode('utf-8-sig')
    web = make_csv(data, None, 'ctrl', channel='web').body.decode('utf-8-sig')
    assert 'Solo manuales' in manual and 'Solo eCommerce' in web
    assert 'Cantidad en líneas confirmadas (UdM)' in manual
    assert ';manual;' in manual and ';web;' not in manual
    assert ';web;' in web and ';manual;' not in web
    old = dict(data, commerce={'finance': data['commerce']['finance']})
    with pytest.raises(HTTPException) as err:
        make_csv(old, None, 'ctrl', channel='web')
    assert err.value.status_code == 409


def test_channel_historical_snapshots_do_not_mislabel_pre_block_c_totals(tmp_path):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.db import Base
    from app.models import User, Connection, Control, Snapshot, now
    from app.history import history_points
    db_engine = create_engine(f"sqlite:///{tmp_path / 'history.db'}")
    Base.metadata.create_all(db_engine)
    with sessionmaker(bind=db_engine)() as db:
        user = User(email='hist-ch', display_name='Hist', password_hash='hash')
        db.add(user); db.flush()
        conn = Connection(owner_id=user.id, alias='X', url='https://odoo.example.com', database='db', login='user', password_ciphertext='XXX')
        db.add(conn); db.flush()
        control = Control(owner_id=user.id, connection_id=conn.id, title='Ventas', kind='ecommerce')
        db.add(control); db.flush()
        old = {'kind':'ecommerce', 'cards': [{'code':'manual_confirmed','value':22,'unit':'pedidos','label':'Incorrecto'}], 'complete':True}
        db.add(Snapshot(owner_id=user.id, control_id=control.id, payload=old, observed_at=now()))
        db.add(Snapshot(owner_id=user.id, control_id=control.id, payload=ecommerce(Source()), observed_at=now()))
        db.commit()
        manual = history_points(db, owner_id=user.id, control_id=control.id, channel='manual')
        assert len(manual) == 1
        assert next(c['value'] for c in manual[0]['cards'] if c['code']=='manual_confirmed') == 1
        assert len(history_points(db, owner_id=user.id, control_id=control.id, channel='all')) == 2
    db_engine.dispose()
