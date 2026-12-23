from datetime import date
from app.metrics import ecommerce, remote_work
from app.temporal import period_metrics, previous_window, PeriodRequestError
from tests.test_metrics import FakeReader
import pytest


def test_ecommerce_compare_same_days_and_channel_without_cross_currency_sums():
    r = ecommerce(FakeReader({'res.currency': [{'id': 125, 'name': 'EUR', 'symbol': '€'},
                                              {'id': 99, 'name': 'USD', 'symbol': '$'}],
        'sale.order': [
            {'id': 1, 'is_ecommerce': True, 'state': 'sale', 'date_order': '2026-09-10 19:30:00', 'currency_id': [125, 'EUR'], 'amount_untaxed': 20},
            {'id': 2, 'is_ecommerce': True, 'state': 'sale', 'date_order': '2026-10-10 11:00:00', 'currency_id': [125, 'EUR'], 'amount_untaxed': 30},
            {'id': 3, 'is_ecommerce': False, 'state': 'sale', 'date_order': '2026-10-10', 'currency_id': [99, 'USD'], 'amount_untaxed': 150},
            {'id': 4, 'is_ecommerce': True, 'state': 'draft', 'date_order': '2026-10-11', 'currency_id': [125, 'EUR'], 'amount_untaxed': 700},
        ]}))
    current = period_metrics(r, date(2026, 10, 1), date(2026, 10, 31), compare='previous', channel='web')
    assert current['current']['totals'] == {'total': 2, 'confirmed': 1, 'cancelled': 0, 'draft': 1}
    assert current['current']['order_values'] == [{'currency_id': '125', 'symbol': '€', 'amount_untaxed': 30.0}]
    assert current['previous']['totals']['confirmed'] == 1
    assert current['variation_percent']['confirmed'] == 0
    assert current['previous']['start'] == '2026-08-31'
    all_channels = period_metrics(r, date(2026, 10, 1), date(2026, 10, 31), channel='all')
    assert len(all_channels['current']['order_values']) == 2


def test_no_previous_nonzero_shows_undefined_variation():
    r = ecommerce(FakeReader({'sale.order': [{'id': 1, 'is_ecommerce': True, 'state': 'sale',
                                              'date_order': '2026-10-13', 'amount_untaxed': 5, 'currency_id': False}]}))
    data = period_metrics(r, date(2026, 10, 1), date(2026, 10, 20))
    assert data['variation_percent']['confirmed'] is None
    assert data['previous']['totals']['confirmed'] == 0


def test_remote_work_period_counts_employee_only_and_freshness():
    r = remote_work(FakeReader({'project.task': [], 'account.analytic.line': [
        {'id': 1, 'employee_id': False, 'unit_amount': 999, 'date': '2026-10-01'},
        {'id': 2, 'employee_id': [4, 'A'], 'unit_amount': 2.25, 'date': '2026-10-01'},
        {'id': 3, 'employee_id': [5, 'B'], 'unit_amount': 3.25, 'date': '2026-09-25'},
    ]}))
    data = period_metrics(r, date(2026, 10, 1), date(2026, 10, 20))
    assert data['current']['totals']['hours_candidate'] == 2.25
    assert data['previous']['totals']['hours_candidate'] == 3.25
    assert data['current']['totals']['parts'] == 1


def test_year_leap_day_and_date_validation():
    assert previous_window(date(2024, 2, 29), date(2024, 3, 1), 'year') == (date(2023, 2, 28), date(2023, 3, 1))
    with pytest.raises(PeriodRequestError):
        period_metrics({'kind': 'ecommerce', 'period_schema': 1, 'daily': []}, date(2026, 10, 20), date(2026, 10, 1))
    with pytest.raises(PeriodRequestError):
        period_metrics({'kind': 'ecommerce', 'period_schema': 1, 'daily': []}, date(2020, 1, 1), date(2026, 10, 1))


def test_old_snapshot_and_installations_are_explicitly_unavailable():
    missing = period_metrics({'kind': 'ecommerce'}, date(2026, 10, 1), date(2026, 10, 20))
    assert missing['reason'] == 'resincronizacion_necesaria'
    no_history = period_metrics({'kind': 'installations'}, date(2026, 10, 1), date(2026, 10, 20))
    assert no_history['reason'] == 'sin_fecha_historica'
