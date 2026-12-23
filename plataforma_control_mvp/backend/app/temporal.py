"""Date-window comparisons based on business-dated aggregates persisted in a snapshot.

A snapshot represents current Odoo record states.  Filtering by date_order is
NOT an event-sourced history of confirmations or cancellations.
"""
import calendar
from collections import defaultdict
from datetime import date, timedelta


class PeriodRequestError(ValueError):
    pass


def previous_window(start: date, end: date, mode: str):
    days = (end - start).days + 1
    if mode == 'none':
        return None
    if mode == 'previous':
        right = start - timedelta(days=1)
        return right - timedelta(days=days - 1), right
    if mode == 'year':
        year = start.year - 1
        day = min(start.day, calendar.monthrange(year, start.month)[1])
        left = start.replace(year=year, day=day)
        return left, left + timedelta(days=days - 1)
    raise PeriodRequestError('Tipo de comparativa no permitido')


def change_percent(current: float, previous: float):
    if previous == 0:
        return 0.0 if current == 0 else None
    return round((current - previous) / abs(previous) * 100, 2)


def iter_window(rows, start: date, end: date, channel: str):
    for row in rows:
        stamp = row.get('date', '')
        if not isinstance(stamp, str) or len(stamp) != 10:
            continue
        # Lexicographic comparison works for validated YYYY-MM-DD fields
        if start.isoformat() <= stamp <= end.isoformat():
            if channel == 'all' or row.get('channel') == channel:
                yield row


def rollup(rows, start: date, end: date, kind: str, channel: str):
    included = list(iter_window(rows, start, end, channel))
    if kind == 'ecommerce':
        totals = {k: sum(int(x.get(k, 0)) for x in included)
                  for k in ('total', 'confirmed', 'cancelled', 'draft')}
        values = defaultdict(float)
        currencies = {}
        by_day = defaultdict(lambda: {'web': 0, 'manual': 0})
        for row in included:
            key = str(row.get('currency_id') or 'desconocida')
            currencies[key] = str(row.get('currency_symbol') or 'Divisa no disponible')
            values[key] += float(row.get('amount_untaxed', 0))
            side = row.get('channel')
            if side in ('web', 'manual'):
                by_day[row['date']][side] += int(row.get('confirmed', 0))
        return {
            'start': start.isoformat(), 'end': end.isoformat(), 'totals': totals,
            'order_values': [{'currency_id': k, 'symbol': currencies[k], 'amount_untaxed': round(v, 2)}
                             for k, v in sorted(values.items()) if abs(v) > 0.00001],
            'series': [{'date': k, **v} for k, v in sorted(by_day.items())],
            'units': round(sum(float(x.get('units', 0)) for x in included), 3),
        }
    if kind == 'remote_work':
        by_day = defaultdict(lambda: {'parts': 0, 'hours_candidate': 0.0})
        for row in included:
            by_day[row['date']]['parts'] += int(row.get('parts', 0))
            by_day[row['date']]['hours_candidate'] += float(row.get('hours_candidate', 0))
        totals = {'parts': sum(x['parts'] for x in by_day.values()),
                  'hours_candidate': round(sum(x['hours_candidate'] for x in by_day.values()), 2)}
        return {'start': start.isoformat(), 'end': end.isoformat(), 'totals': totals,
                'order_values': [], 'series': [{'date': k, 'parts': v['parts'],
                'hours_candidate': round(v['hours_candidate'], 2)} for k, v in sorted(by_day.items())]}
    raise PeriodRequestError('No se dispone de motor temporal para este control')


def period_metrics(payload: dict, start: date, end: date, *, compare='previous', channel='all'):
    if start > end:
        raise PeriodRequestError('La fecha inicial no puede ser posterior a la final')
    if (end - start).days > 1095:
        raise PeriodRequestError('El intervalo máximo es de 1096 días')
    kind = payload.get('kind')
    if kind not in ('ecommerce', 'remote_work'):
        return {'available': False, 'reason': 'sin_fecha_historica',
                'message': 'Este control muestra un estado actual; no existe historial de cambios de etapa validado.'}
    if channel not in ('all', 'web', 'manual') or compare not in ('previous', 'year', 'none'):
        raise PeriodRequestError('Filtro no admitido')
    if kind == 'remote_work' and channel != 'all':
        raise PeriodRequestError('No existe un canal web/manual para partes de horas')
    if payload.get('period_schema') != 1 or not isinstance(payload.get('daily'), list):
        return {'available': False, 'reason': 'resincronizacion_necesaria',
                'message': 'Sincroniza la tarjeta para habilitar filtros temporales sobre los nuevos datos agregados.'}
    covered_from = (payload.get('commerce') or {}).get('period_from') if kind == 'ecommerce' else None
    if covered_from and start.isoformat() < covered_from:
        return {'available': False, 'reason': 'fuera_de_cobertura',
                'message': f'El análisis comercial solo conserva pedidos desde {covered_from}. Selecciona un período posterior.'}
    rows = payload['daily']
    current = rollup(rows, start, end, kind, channel)
    prior_dates = previous_window(start, end, compare)
    comparison_outside = bool(covered_from and prior_dates and prior_dates[0].isoformat() < covered_from)
    if comparison_outside:
        prior_dates = None
    prior = rollup(rows, *prior_dates, kind, channel) if prior_dates else None
    variation = {}
    if prior:
        variation = {k: change_percent(v, prior['totals'][k]) for k, v in current['totals'].items()}
    # Financial figures are intentionally NOT channel/SKU-attributed.  Show
    # them only when the UI selects all channels, and label the company scope.
    if kind == 'ecommerce' and channel == 'all':
        finance = (payload.get('commerce') or {}).get('finance') or {}
        if finance.get('available'):
            def finance_window(left, right):
                grouped = defaultdict(lambda: {'invoiced': 0.0, 'refunded': 0.0, 'invoice_count': 0, 'paid_count': 0})
                names = {}
                for row in payload.get('commerce', {}).get('finance_daily', []):
                    if left.isoformat() <= row.get('date', '') <= right.isoformat():
                        cid = str(row.get('currency_id') or 'desconocida')
                        names[cid] = row.get('currency_symbol') or 'Divisa no disponible'
                        for key in grouped[cid]:
                            grouped[cid][key] += float(row.get(key, 0))
                return {'scope': 'compania_completa', 'by_currency': [
                    {'currency_id': cid, 'symbol': names[cid],
                     **{k: round(v, 2) if k in ('invoiced', 'refunded') else int(v) for k, v in vals.items()}}
                    for cid, vals in sorted(grouped.items())]}
            current['finance'] = finance_window(start, end)
            if prior_dates:
                prior['finance'] = finance_window(*prior_dates)
    notes = ([
        'Los estados son los actuales; date_order NO acredita cuándo se confirmó o canceló cada pedido.',
        'Importes = valor sin impuestos de pedidos confirmados según estado ACTUAL; no facturación ni cobros.',
        'Los importes se presentan por divisa, sin sumar divisas distintas.',
        'La facturación contabilizada corresponde a la compañía completa, no al canal ni a productos filtrados.',
        'El estado «pagado» no acredita cobro bancario real.',
    ] if kind == 'ecommerce' else [
        'Las fechas corresponden a los partes de horas. unit_amount solo se trata como horas candidatas.',
    ])
    if comparison_outside:
        notes.append(f'Comparación omitida: el período anterior empieza antes del inicio disponible ({covered_from}).')
    if payload.get('undated'):
        notes.append(f"{payload['undated']} registros sin fecha válida excluidos del análisis temporal.")
    if not payload.get('complete', True):
        notes.append('Extracción incompleta: las cifras del intervalo y las variaciones no son definitivas.')
    if prior and prior['totals'] and any(v is None for v in variation.values()):
        notes.append('Cuando el periodo anterior es cero, la variación porcentual no está definida.')
    return {'available': True, 'kind': kind, 'channel': channel, 'compare': compare,
            'current': current, 'previous': prior, 'variation_percent': variation,
            'complete': bool(payload.get('complete', False)), 'notes': notes,
            'source': 'agregados_diarios_de_ultima_sincronizacion',
            'snapshot_has_historical_events': False}
