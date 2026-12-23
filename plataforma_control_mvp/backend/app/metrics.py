"""Conservative read-only metrics. No project margin or employee ranking."""
from collections import Counter, defaultdict
from datetime import datetime, date, timezone
import calendar
from app.config import settings
from decimal import Decimal
from app.odoo import relation_id, analytic_ids, OdooError


def num(v):
    if type(v) not in (int, float):
        return 0.0
    return float(v)


def month(value):
    if isinstance(value, str) and len(value) >= 7:
        return value[:7]
    return "sin_fecha"


def business_day(value):
    """Odoo date/date_order string, no UTC conversion (business date as stored)."""
    if not isinstance(value, str) or len(value) < 10:
        return None
    try:
        return date.fromisoformat(value[:10]).isoformat()
    except ValueError:
        return None


def summary(kind, cards, series=None, warnings=None, *, details=None, complete=True,
            daily=None, undated=0):
    return {"kind": kind, "cards": cards, "series": series or [], "warnings": warnings or [],
            "details": details or [], "complete": complete, "data_provenance": "sincronizacion_odoo",
            "period_schema": 1 if daily is not None else None, "daily": daily, "undated": undated}


def currency_symbols(reader, currency_ids, company_id=None):
    """Resolve Odoo currency IDs to the actual symbol (never display raw IDs as units).

    Do not assume ID 125 is EUR across databases. If access fails, mark unknown.
    """
    currency_ids = {v for v in currency_ids if type(v) is int and v > 0}
    if not currency_ids:
        return {}
    try:
        rows, complete = reader.rows("res.currency", ["id", "name", "symbol"],
                                     [("id", "in", sorted(currency_ids))], company_id=company_id)
        if not complete:
            return {}
        return {item["id"]: (item.get("symbol") or item.get("name") or "Divisa no disponible")
                for item in rows if item.get("id") in currency_ids}
    except OdooError:
        return {}


def currency_label(symbols, currency_id):
    return symbols.get(currency_id, "Divisa no disponible")


def rolling_cutoff(months, today=None):
    """Rolling *calendar* months. Feb 29 -> Feb 28 in a nonleap year."""
    today = today or datetime.now(timezone.utc).date()
    y, m = divmod(today.year * 12 + today.month - 1 - months, 12)
    return date(y, m + 1, min(today.day, calendar.monthrange(y, m + 1)[1]))


def ecommerce(reader, company_id=None, options=None):
    """Order analytics and separately scoped posted-invoice analytics.

    Line/product filters affect sales orders and order values, never invoice
    totals: invoices cannot reliably be allocated to SKU/channel by header.
    A snapshot reflects current Odoo states, not event-time sales history.
    """
    options = options or {}
    product_filter = options.get('product_id')
    category_filter = options.get('category_id')
    filtered = bool(product_filter or category_filter)
    # "is_ecommerce" is not a guaranteed sale.order field in Odoo 18.
    # website_sale exposes website_id; without either field the company can
    # legitimately have no website integration and all visible orders are manual.
    channel_field = 'is_ecommerce'  # compatibility for older test/custom readers
    channel_known = True
    if callable(getattr(reader, 'fields', None)):
        available = reader.fields('sale.order')
        if 'website_id' in available:
            channel_field = 'website_id'
        elif 'is_ecommerce' in available:
            channel_field = 'is_ecommerce'
        else:
            channel_field = None
            channel_known = False
    order_fields = ['id', 'state', 'date_order', 'amount_untaxed', 'currency_id', 'company_id']
    if channel_field:
        order_fields.append(channel_field)
    cutoff = rolling_cutoff(settings.ecommerce_months)
    date_domain = [('date_order', '>=', cutoff.isoformat() + ' 00:00:00')]
    max_orders = max(1, min(settings.ecommerce_max_orders, settings.max_sync_records))
    # Production readers select the newest N IDs *in Odoo* and reuse the bounded
    # set incrementally. Simple test readers retain their rows() API.
    recent = getattr(reader, 'recent_orders', None)
    if callable(recent):
        orders, orders_ok = recent(order_fields, date_domain, company_id=company_id, limit=max_orders)
    else:
        orders, orders_ok = reader.rows('sale.order', order_fields,
                                        date_domain, company_id=company_id)
        orders = [o for o in orders if not business_day(o.get('date_order'))
                  or business_day(o['date_order']) >= cutoff.isoformat()]
        if len(orders) > max_orders:
            orders = sorted(orders, key=lambda o: (o.get('date_order') or '', o['id']),
                            reverse=True)[:max_orders]
            orders_ok = False

    def order_channel(order):
        return 'web' if channel_field and bool(order.get(channel_field)) else 'manual'
    order_ids = [o['id'] for o in orders]
    order_map = {o['id']: o for o in orders}
    warnings = [
        'Las fechas de pedidos son date_order; su estado es el actual, no un histórico de confirmaciones.',
        'Pedidos e importes de pedido NO equivalen a facturación ni a cobros.',
        'No se suman importes en divisas distintas.',
    ]
    if not channel_known:
        warnings.append('La instancia Odoo no dispone de website_id ni is_ecommerce: pedidos clasificados como manuales.')
    warnings.append(f'Período comercial analizado: desde {cutoff.isoformat()} (últimos {settings.ecommerce_months} meses).')
    if not orders_ok:
        warnings.append(f'COBERTURA PARCIAL: más de {max_orders} pedidos en el período. Solo se analizaron los {max_orders} más recientes; los totales NO son los de todo el período.')
    lines, lines_ok = [], True
    max_lines = max(1, min(settings.ecommerce_max_lines, settings.max_sync_records))
    total_lines = 0
    product_names, product_templates, template_categories, category_names = {}, {}, {}, {}
    category_descendants = set()
    metadata_ok = True
    # Fetch only lines belonging to order headers visible in this company.
    if order_ids:
        try:
            # Check the overall line budget FIRST. Never download thousands of
            # lines only to discover that their aggregate is unusable.
            count = getattr(reader, 'count', None)
            if callable(count):
                total_lines = count('sale.order.line',
                    [('order_id', 'in', order_ids)], company_id=company_id)
                if total_lines > max_lines:
                    lines_ok = False
            if lines_ok:
                # Stable bucket boundaries: inserting a new order should only
                # invalidate ONE cached group of order lines, not every 250-ID
                # slice in a positional list (which shifts when IDs change).
                buckets = defaultdict(list)
                for oid in sorted(order_ids):
                    buckets[oid // 500].append(oid)
                for key in sorted(buckets):
                    group = buckets[key]
                    for start in range(0, len(group), 250):
                        batch, ok_batch = reader.rows('sale.order.line',
                            ['id', 'order_id', 'product_id', 'product_uom_qty',
                             'product_uom', 'price_subtotal', 'display_type'],
                            [('order_id', 'in', group[start:start + 250])],
                            company_id=company_id)
                        lines.extend(batch)
                        lines_ok = lines_ok and ok_batch
                        if len(lines) > max_lines or not lines_ok:
                            lines_ok = False
                            break
                    if not lines_ok:
                        break
        except OdooError:
            if filtered:
                raise OdooError('No se pueden aplicar filtros de producto sin leer las líneas de venta')
            lines_ok = False
            warnings.append('No se pudieron consultar líneas de pedido: unidades, productos y categorías no disponibles.')
    if not lines_ok:
        # Never expose partial rankings/units as though they were accurate.
        lines = []
        warnings.append(f'Líneas no disponibles o por encima del máximo de {max_lines}: se ocultan unidades y rankings, pero se mantienen los importes de cabecera de pedido.')
    if filtered and not lines_ok:
        raise OdooError('Líneas incompletas: no se puede aplicar el filtro de producto/categoría de forma fiable')

    products = sorted({relation_id(line.get('product_id')) for line in lines
                       if relation_id(line.get('product_id'))})
    if products and len(products) > max_orders:
        metadata_ok = False
        warnings.append(f'Metadatos de {len(products)} productos: supera el máximo de {max_orders}; rankings ocultos.')
        if category_filter:
            raise OdooError('Demasiados productos distintos para aplicar el filtro de categoría con seguridad')
    if products and metadata_ok:
        try:
            product_rows, ok_products = reader.rows('product.product',
                ['id', 'display_name', 'product_tmpl_id'], [('id', 'in', products)], company_id=company_id, archived=True)
            product_names = {p['id']: p.get('display_name') or f"Producto {p['id']}" for p in product_rows}
            product_templates = {p['id']: relation_id(p.get('product_tmpl_id')) for p in product_rows}
            template_ids = sorted({t for t in product_templates.values() if t})
            tmpl_rows, ok_templates = (reader.rows('product.template', ['id', 'categ_id'],
                [('id', 'in', template_ids)], company_id=company_id, archived=True) if template_ids else ([], True))
            template_categories = {p['id']: relation_id(p.get('categ_id')) for p in tmpl_rows}
            category_ids = sorted({c for c in template_categories.values() if c})
            cat_rows, ok_cats = (reader.rows('product.category', ['id', 'complete_name'],
                [('id', 'in', category_ids)], company_id=company_id, archived=True) if category_ids else ([], True))
            category_names = {c['id']: c.get('complete_name') or str(c['id']) for c in cat_rows}
            metadata_ok = all((ok_products, ok_templates, ok_cats)) and (
                {row['id'] for row in product_rows} == set(products)) and (
                {row['id'] for row in tmpl_rows} == set(template_ids)) and (
                {row['id'] for row in cat_rows} == set(category_ids))
        except OdooError:
            metadata_ok = False
        if not metadata_ok:
            if category_filter:
                raise OdooError('No se pudo resolver la categoría de los productos; filtro no aplicado')
            warnings.append('Metadatos de productos incompletos: algunos nombres/categorías pueden no estar disponibles.')
    if category_filter:
        # Odoo child_of includes descendants as well as the selected category.
        try:
            descendants, ok_desc = reader.rows('product.category', ['id'],
                [('id', 'child_of', category_filter)], company_id=company_id)
        except OdooError:
            raise OdooError('No se pudo consultar el árbol de categorías') from None
        if not ok_desc:
            raise OdooError('Categorías incompletas: no se puede aplicar el filtro con seguridad')
        category_descendants = {c['id'] for c in descendants}
        if not category_descendants:
            raise OdooError('La categoría seleccionada no está disponible con estos permisos')

    def is_relevant(line):
        if line.get('display_type') not in (None, False):
            return False
        pid = relation_id(line.get('product_id'))
        if not pid:
            return not filtered
        if product_filter and pid != product_filter:
            return False
        if category_filter and template_categories.get(product_templates.get(pid)) not in category_descendants:
            return False
        return True

    selected_lines = [line for line in lines if relation_id(line.get('order_id')) in order_map and is_relevant(line)]
    matched_order_ids = {relation_id(l.get('order_id')) for l in selected_lines}
    selected_orders = [o for o in orders if not filtered or o['id'] in matched_order_ids]
    web, manual, by_month = Counter(), Counter(), defaultdict(lambda: {'web': 0, 'manual': 0})
    values = defaultdict(float)
    dated = defaultdict(lambda: {'total': 0, 'confirmed': 0, 'cancelled': 0, 'draft': 0, 'amount_untaxed': 0.0, 'units': 0.0})
    undated = 0
    line_values, order_units = defaultdict(float), defaultdict(float)
    top_product, top_categories = defaultdict(lambda: {'units': 0.0, 'orders': set()}), defaultdict(lambda: {'units': 0.0, 'orders': set()})
    unit_types = set()
    channel_products = {c: defaultdict(lambda: {'units': 0.0, 'orders': set()}) for c in ('web', 'manual')}
    channel_categories = {c: defaultdict(lambda: {'units': 0.0, 'orders': set()}) for c in ('web', 'manual')}
    # Never silently invent filtered order subtotals when the line data are incomplete.
    if lines_ok:
        for line in selected_lines:
            oid = relation_id(line.get('order_id'))
            if order_map[oid].get('state') not in ('sale', 'done'):
                continue
            qty = num(line.get('product_uom_qty'))
            line_values[oid] += num(line.get('price_subtotal'))
            order_units[oid] += qty
            pid = relation_id(line.get('product_id'))
            if pid:
                group = order_channel(order_map[oid])
                channel_products[group][pid]['units'] += qty
                channel_products[group][pid]['orders'].add(oid)
                top_product[pid]['units'] += qty
                top_product[pid]['orders'].add(oid)
                cat = template_categories.get(product_templates.get(pid))
                if cat:
                    channel_categories[group][cat]['units'] += qty
                    channel_categories[group][cat]['orders'].add(oid)
                    top_categories[cat]['units'] += qty
                    top_categories[cat]['orders'].add(oid)
                if line.get('product_uom'):
                    unit_types.add(relation_id(line.get('product_uom')))
    confirmed_states = {'sale', 'done'}
    for order in selected_orders:
        state = order.get('state') or 'unknown'
        group = order_channel(order)
        bucket = web if group == 'web' else manual
        bucket[state] += 1
        cid = relation_id(order.get('currency_id'))
        order_id = order['id']
        amount = (line_values.get(order_id, 0.0) if filtered else num(order.get('amount_untaxed')))
        qty = order_units.get(order_id, 0.0)
        day = business_day(order.get('date_order'))
        if day:
            row = dated[(day, group, cid)]
            row['total'] += 1
            if state in confirmed_states:
                row['confirmed'] += 1
                row['amount_untaxed'] += amount
                row['units'] += qty
            elif state == 'cancel':
                row['cancelled'] += 1
            elif state == 'draft':
                row['draft'] += 1
        else:
            undated += 1
        if state in confirmed_states:
            by_month[month(order.get('date_order'))][group] += 1
            values[(group, str(cid or 'desconocida'))] += amount

    cards = [
        {'code': 'total_orders', 'label': 'Pedidos manuales + web', 'value': len(selected_orders), 'unit': 'pedidos'},
        {'code': 'confirmed_orders', 'label': 'Pedidos confirmados', 'value': web['sale'] + web['done'] + manual['sale'] + manual['done'], 'unit': 'pedidos'},
        {'code': 'web_orders', 'label': 'Pedidos web (todos)', 'value': sum(web.values()), 'unit': 'pedidos'},
        {'code': 'web_confirmed', 'label': 'Web confirmados', 'value': web['sale'] + web['done'], 'unit': 'pedidos'},
        {'code': 'manual_orders', 'label': 'Pedidos manuales', 'value': sum(manual.values()), 'unit': 'pedidos'},
        {'code': 'manual_confirmed', 'label': 'Manuales confirmados', 'value': manual['sale'] + manual['done'], 'unit': 'pedidos'},
        {'code': 'web_cancelled', 'label': 'Web cancelados', 'value': web['cancel'], 'unit': 'pedidos'},
    ]
    if lines_ok and orders_ok and order_ids:
        cards.append({'code': 'units_ordered', 'label': 'Cantidad en líneas confirmadas',
                      'value': round(sum(order_units.values()), 3), 'unit': 'UdM de venta'})
    currency_ids = {int(cid) for (_, cid) in values if cid.isdigit()}
    symbols = currency_symbols(reader, currency_ids | {relation_id(o.get('currency_id')) for o in selected_orders if relation_id(o.get('currency_id'))}, company_id)
    for (group, currency), val in sorted(values.items()):
        symbol = currency_label(symbols, int(currency) if currency.isdigit() else None)
        cards.append({'code': f'order_value_{group}_{currency}',
            'label': f'PV confirmados sin impuestos · {group}', 'value': round(val, 2),
            'unit': symbol, 'provisional': True})
    # Currency-specific average order value. Never mix different currencies.
    for cid in sorted({relation_id(o.get('currency_id')) for o in selected_orders if relation_id(o.get('currency_id'))}):
        group_orders = [o for o in selected_orders if relation_id(o.get('currency_id')) == cid and o.get('state') in confirmed_states]
        if group_orders:
            amount = sum(line_values.get(o['id'], 0) if filtered else num(o.get('amount_untaxed')) for o in group_orders)
            cards.append({'code': f'average_ticket_{cid}', 'label': 'Ticket medio de pedidos confirmados',
                'value': round(amount / len(group_orders), 2), 'unit': currency_label(symbols, cid), 'provisional': True})
    if len(unit_types) > 1:
        warnings.append('Cantidad en líneas: mezcla distintas unidades de medida, no equiparar el total con unidades físicas.')
    if not orders_ok or not lines_ok or not metadata_ok:
        warnings.append('Extracción comercial incompleta: revisa permisos y límites de registros antes de usar rankings o filtros.')
    if undated:
        warnings.append(f'{undated} pedidos sin fecha interpretable: fuera solo de las comparativas temporales.')
    def ranked(mapping, names, key):
        return [{'id': pid, 'name': names.get(pid, f'ID {pid}'), 'units': round(v['units'], 3),
                 'orders': len(v['orders'])} for pid, v in sorted(mapping.items(),
                 key=lambda item: (-item[1]['units'], item[0]))[:10]]
    if category_filter:
        warnings.append('El filtro de categoría incluye sus subcategorías de Odoo.')
    daily = [{'date': day, 'channel': channel, 'currency_id': cid,
              'currency_symbol': currency_label(symbols, cid),
              **{k: round(v, 2) if k in ('amount_untaxed', 'units') else v for k, v in aggregate.items()}}
             for (day, channel, cid), aggregate in sorted(dated.items(),
                 key=lambda item: (item[0][0], item[0][1], item[0][2] or 0))]
    # Global channel selector uses the SAME snapshot for KPI, rankings and
    # monthly evolution. It never needs to resync or rewrite a user's card.
    def scoped_cards(channel):
        if channel == 'all':
            return cards
        group_orders = [o for o in selected_orders if order_channel(o) == channel]
        count = web if channel == 'web' else manual
        result = [
            {'code': f'{channel}_orders', 'label': 'Pedidos web (todos)' if channel == 'web' else 'Pedidos manuales',
             'value': sum(count.values()), 'unit': 'pedidos'},
            {'code': f'{channel}_confirmed', 'label': 'Web confirmados' if channel == 'web' else 'Manuales confirmados',
             'value': count['sale'] + count['done'], 'unit': 'pedidos'},
            {'code': f'{channel}_cancelled', 'label': 'Web cancelados' if channel == 'web' else 'Manuales cancelados',
             'value': count['cancel'], 'unit': 'pedidos'},
        ]
        if lines_ok and orders_ok:
            result.append({'code': 'units_ordered', 'label': 'Cantidad en líneas confirmadas',
                           'value': round(sum(order_units[o['id']] for o in group_orders), 3), 'unit': 'UdM de venta'})
        currencies = sorted({relation_id(o.get('currency_id')) for o in group_orders if relation_id(o.get('currency_id'))})
        for cid in currencies:
            confirmed = [o for o in group_orders if relation_id(o.get('currency_id')) == cid and o.get('state') in confirmed_states]
            if not confirmed:
                continue
            amount = sum(line_values[o['id']] if filtered else num(o.get('amount_untaxed')) for o in confirmed)
            unit = currency_label(symbols, cid)
            result.extend([
                {'code': f'order_value_{channel}_{cid}', 'label': 'PV confirmados sin impuestos',
                 'value': round(amount, 2), 'unit': unit, 'provisional': True},
                {'code': f'average_ticket_{cid}', 'label': 'Ticket medio de pedidos confirmados',
                 'value': round(amount / len(confirmed), 2), 'unit': unit, 'provisional': True},
            ])
        return result

    channel_views = {}
    for channel in ('all', 'manual', 'web'):
        channel_views[channel] = {
            'cards': scoped_cards(channel),
            'series': [{'period': m, 'web': v['web'] if channel in ('all', 'web') else 0,
                        'manual': v['manual'] if channel in ('all', 'manual') else 0}
                       for m, v in sorted(by_month.items())],
            'top_products': ranked(top_product if channel == 'all' else channel_products[channel], product_names, 'product') if orders_ok and lines_ok and metadata_ok else [],
            'top_categories': ranked(top_categories if channel == 'all' else channel_categories[channel], category_names, 'category') if orders_ok and lines_ok and metadata_ok else [],
        }

    commerce = {'filter_product_id': product_filter, 'filter_category_id': category_filter,
                'period_from': cutoff.isoformat(), 'period_months': settings.ecommerce_months,
                'max_orders': max_orders, 'max_lines': max_lines,
                'orders_analyzed': len(orders), 'orders_truncated': not orders_ok,
                'lines_truncated': not lines_ok,
                'lines_available': bool(orders_ok and lines_ok and metadata_ok),
                'top_products': ranked(top_product, product_names, 'product'),
                'top_categories': ranked(top_categories, category_names, 'category'),
                'channel_views': channel_views, 'channel_field': channel_field,
                'finance': {'available': False, 'reason': 'No se han podido consultar facturas'},
                'finance_daily': []}
    # Accounting figures are COMPANY WIDE: invoice headers cannot safely be
    # allocated to sale channels or selected SKUs without reconciliation details.
    try:
        invoice_domain = [('move_type', 'in', ['out_invoice', 'out_refund']),
                          ('state', '=', 'posted'), ('invoice_date', '>=', cutoff.isoformat())]
        # Finance is complementary. Do not pull an unbounded accounting ledger
        # just because there are few sales orders in the chosen period.
        invoice_count = (reader.count('account.move', invoice_domain, company_id=company_id)
                         if callable(getattr(reader, 'count', None)) else None)
        if invoice_count is not None and invoice_count > max_orders:
            invoices, invoice_ok = [], False
        else:
            invoices, invoice_ok = reader.rows('account.move',
                ['id', 'move_type', 'state', 'invoice_date', 'amount_total',
                 'amount_residual', 'payment_state', 'currency_id', 'company_id'],
                invoice_domain, company_id=company_id)
        buckets = defaultdict(lambda: {'invoiced': 0.0, 'refunded': 0.0, 'paid_count': 0, 'invoice_count': 0})
        finance_daily = defaultdict(lambda: {'invoiced': 0.0, 'refunded': 0.0, 'paid_count': 0, 'invoice_count': 0})
        inv_currency_ids = set()
        for inv in invoices:
            cid = relation_id(inv.get('currency_id'))
            if not cid:
                continue
            inv_currency_ids.add(cid)
            bill = inv.get('move_type') == 'out_invoice'
            amount = num(inv.get('amount_total'))
            key = 'invoiced' if bill else 'refunded'
            buckets[cid][key] += amount
            if bill:
                buckets[cid]['invoice_count'] += 1
                if inv.get('payment_state') == 'paid':
                    buckets[cid]['paid_count'] += 1
            day = business_day(inv.get('invoice_date'))
            if day:
                finance_daily[(day, cid)][key] += amount
                if bill:
                    finance_daily[(day, cid)]['invoice_count'] += 1
                    if inv.get('payment_state') == 'paid':
                        finance_daily[(day, cid)]['paid_count'] += 1
        inv_symbols = currency_symbols(reader, inv_currency_ids, company_id)
        commerce['finance'] = {'available': invoice_ok, 'scope': 'compania_completa',
            'by_currency': [{'currency_id': cid, 'symbol': currency_label(inv_symbols, cid),
                             **{key: round(val, 2) if key in ('invoiced', 'refunded') else val for key, val in amounts.items()}}
                           for cid, amounts in sorted(buckets.items())] if invoice_ok else [],
            'reason': None if invoice_ok else 'Facturas no disponibles: se superó el límite de volumen o la extracción fue incompleta'}
        commerce['finance_daily'] = [{'date': day, 'currency_id': cid,
            'currency_symbol': currency_label(inv_symbols, cid), **{k: round(v, 2) if k in ('invoiced', 'refunded') else v for k, v in vals.items()}}
            for (day, cid), vals in sorted(finance_daily.items())] if invoice_ok else []
        if not invoice_ok:
            warnings.append('Facturación incompleta: se ocultan los importes para evitar totales falsos.')
    except OdooError:
        warnings.append('Facturación no disponible: la conexión no puede leer facturas contabilizadas.')
    warnings.append('Facturación: facturas contabilizadas desde el inicio del período comercial de toda la compañía; NO atribuida a web, producto o categoría.')
    warnings.append('Facturas pagadas = payment_state=paid; NO es importe cobrado ni acredita ingreso bancario. Cobros reales: no disponibles sin conciliaciones verificables.')
    return {**summary('ecommerce', cards, [{'period': m, **vals} for m, vals in sorted(by_month.items())],
                      warnings, complete=orders_ok and lines_ok and metadata_ok,
                      daily=daily, undated=undated), 'commerce': commerce}

def installation_stage_name(stage_id, raw_name):
    """Translate only the *known* English stage identifiers from OPT.

    Do not reinterpret unrelated custom stages or stages with reused IDs:
    Odoo IDs are local to each database. The pair (ID, label) is deliberate.
    """
    names = {
        (1, "To Do"): "Pendientes",
        (2, "In Progress"): "En ejecución",
        (3, "Done"): "Finalizado y cobrado",
    }
    if not isinstance(raw_name, str) or not raw_name.strip():
        return "Sin etapa"
    return names.get((stage_id, raw_name.strip()), raw_name.strip())


def project_updated_key(project):
    """Odoo write_date (UTC timestamp string) newest first, deterministic ID tie-break."""
    return (project.get("write_date") or "", project.get("id") or 0)


def installations(reader, company_id=None, options=None):
    options = options or {}
    # Business rule: archived projects must be ignored completely by the dashboard.
    # Explicit domain complements active_test to prevent archived leakage.
    project_id = options.get("project_id")
    project_domain = [("active", "=", True)]
    if project_id:
        project_domain.append(("id", "=", project_id))
    projects, ok_projects = reader.rows("project.project", ["id", "name", "active", "stage_id", "account_id", "company_id", "write_date", "create_date", "date_start", "date"],
                                       project_domain, company_id=company_id) 
    projects = [p for p in projects if p.get("active", True)]
    # Extra data for the in-platform project detail; failures must not hide the projects.
    # is_closed is available on project.task in the audited Odoo 18 instance.
    task_rows, ok_tasks = [], True
    if projects:
        try:
            task_rows, ok_tasks = reader.rows(
                "project.task", ["id", "project_id", "is_closed"],
                [("project_id", "in", [p["id"] for p in projects])], company_id=company_id)
        except OdooError:
            ok_tasks = False
    tasks_by_project = Counter()
    closed_by_project = Counter()
    active_project_ids = {p["id"] for p in projects}
    for task in task_rows:
        task_pid = relation_id(task.get("project_id"))
        if task_pid not in active_project_ids:
            continue
        tasks_by_project[task_pid] += 1
        if task.get("is_closed") is True:
            closed_by_project[task_pid] += 1
    purchases, ok_orders = reader.rows("purchase.order", ["id", "project_id", "state", "currency_id", "amount_untaxed", "company_id"],
                                      company_id=company_id, archived=True)
    lines, ok_lines = reader.rows("account.analytic.line", ["id", "project_id", "account_id", "employee_id", "unit_amount"],
                                 company_id=company_id, archived=True)
    # Restrict purchase lines to purchase headers visible in the target company.
    purchase_ids = [order["id"] for order in purchases]
    purchase_lines, ok_plines = (reader.rows("purchase.order.line", ["id", "order_id", "analytic_distribution"],
                                           [("order_id", "in", purchase_ids)], company_id=company_id, archived=True)
                                 if purchase_ids else ([], True))
    complete = all((ok_projects, ok_orders, ok_lines, ok_plines, ok_tasks))
    project_map = {p["id"]: p for p in projects}
    account_to_project = {}
    repeated_accounts = set()
    for p in projects:
        account = relation_id(p.get("account_id"))
        if account:
            if account in account_to_project and account_to_project[account] != p["id"]:
                repeated_accounts.add(account)
            account_to_project[account] = p["id"]
    for a in repeated_accounts:
        del account_to_project[a]
    work = Counter()
    hours = defaultdict(float)
    for line in lines:
        pid = relation_id(line.get("project_id"))
        if pid in project_map:
            work[pid] += 1
            if line.get("employee_id"):
                hours[pid] += num(line.get("unit_amount"))
    orders_by_id = {p["id"]: p for p in purchases}
    order_counts = Counter()
    committed = defaultdict(float)
    for order in purchases:
        pid = relation_id(order.get("project_id"))
        if pid not in project_map:
            continue
        order_counts[pid] += 1
        if order.get("state") in ("purchase", "done"):
            cid = str(relation_id(order.get("currency_id")) or "desconocida")
            committed[(pid, cid)] += num(order.get("amount_untaxed"))
    conflicts = Counter()
    ambiguous = Counter()
    for pl in purchase_lines:
        oid = relation_id(pl.get("order_id"))
        header_pid = relation_id(orders_by_id.get(oid, {}).get("project_id"))
        a_ids, is_ambiguous = analytic_ids(pl.get("analytic_distribution"))
        matches = {account_to_project[a] for a in a_ids if a in account_to_project}
        if is_ambiguous and matches:
            for pid in matches:
                ambiguous[pid] += 1
        if header_pid in project_map and any(pid != header_pid for pid in matches):
            conflicts[header_pid] += 1
            for pid in matches - {header_pid}:
                conflicts[pid] += 1
        # no costs computed from these lines, to prevent duplicate attributions
    active = len(projects)
    cards = [
        {"code": "active_projects", "label": "Instalaciones activas", "value": active, "unit": "proyectos"},
        {"code": "purchase_orders_linked", "label": "Pedidos de compra vinculados", "value": sum(order_counts.values()), "unit": "pedidos"},
        {"code": "analytic_lines_linked", "label": "Líneas analíticas vinculadas", "value": sum(work.values()), "unit": "líneas"},
        {"code": "purchase_conflicts", "label": "Conflictos de imputación (referencias)", "value": sum(conflicts.values()), "unit": "referencias", "provisional": True},
    ]
    symbols = currency_symbols(reader,
                               (int(cid) for (_, cid) in committed if cid.isdigit()), company_id)
    detail = []
    for pid in sorted(project_map, key=lambda i: project_updated_key(project_map[i]), reverse=True):
        p = project_map[pid]
        amounts = [{"currency_symbol": currency_label(symbols, int(currency) if currency.isdigit() else None),
                    "amount_untaxed": round(value, 2)}
                   for (project, currency), value in sorted(committed.items()) if project == pid]
        stage_value = p.get("stage_id")
        stage_id = relation_id(stage_value)
        raw_stage = (str(stage_value[1]) if isinstance(stage_value, (tuple, list)) and len(stage_value) > 1 else "Sin etapa")
        stage_name = installation_stage_name(stage_id, raw_stage)
        detail.append({"project_id": pid, "name": p.get("name") or f"Proyecto #{pid}", "active": True,
                       "stage_id": stage_id, "stage_name": stage_name,
                       "write_date": p.get("write_date") or None,
                       "create_date": p.get("create_date") or None,
                       "date_start": p.get("date_start") or None,
                       "date_deadline": p.get("date") or None,
                       "task_count": tasks_by_project[pid] if ok_tasks else None,
                       "closed_tasks": closed_by_project[pid] if ok_tasks else None,
                       "account_id": relation_id(p.get("account_id")), "purchase_orders": order_counts[pid],
                       "analytic_lines": work[pid], "candidate_hours": round(hours[pid], 4),
                       "commitments": amounts, "conflict_references": conflicts[pid],
                       "ambiguous_distributions": ambiguous[pid]})
    return summary("installations", cards, warnings=[
        "Solo se presentan proyectos activos; los archivados se excluyen del panel y de los recuentos.",
        "Las horas son candidatas de líneas con empleado; falta validar unidad y naturaleza.",
        "Compras = compromisos sin impuestos de pedidos confirmados, no gastos contabilizados.",
        "Las distribuciones analíticas ambiguas y los conflictos quedan señalados, no se imputan como costes.",
        "La etapa de proyecto procede del Kanban de Odoo; no equivale a porcentaje físico de progreso.",
        *([] if ok_tasks else ["No se pudieron consultar las tareas del proyecto; el desglose de tareas no está disponible."]),
        "La rentabilidad no se recalcula en el resumen global: al abrir un proyecto se consulta el tablero oficial de Odoo.",
        *([] if complete else ["Extracción incompleta: revisa límites y volumen antes de utilizar los recuentos."])
    ], details=detail, complete=complete)


def remote_work(reader, company_id=None, options=None):
    options = options or {}
    assignee = options.get("assignee_user_id")
    employee = options.get("employee_id")
    project_id = options.get("project_id")
    if assignee is not None and (type(assignee) is not int or assignee <= 0):
        raise OdooError("Filtro de usuario inválido")
    if employee is not None and (type(employee) is not int or employee <= 0):
        raise OdooError("Filtro de empleado inválido")
    domain_tasks = [("user_ids", "in", [assignee])] if assignee else []
    if project_id:
        domain_tasks.append(("project_id", "=", project_id))
    tasks, ok_tasks = reader.rows("project.task", ["id", "project_id", "user_ids", "stage_id", "state", "allocated_hours", "date_deadline"],
                                  domain_tasks, company_id=company_id)
    domain_hours = [("employee_id", "=", employee)] if employee else []
    if project_id:
        domain_hours.append(("project_id", "=", project_id))
    # IMPORTANT: Filtering task assignee does not prove hour authorship.
    timesheets, ok_hours = reader.rows("account.analytic.line", ["id", "project_id", "task_id", "employee_id", "unit_amount", "date"],
                                      domain_hours, company_id=company_id)
    states = Counter(t.get("state") or "sin_estado" for t in tasks)
    valid = [t for t in timesheets if t.get("employee_id")]
    by_month = defaultdict(float)
    by_day = defaultdict(lambda: {"parts": 0, "hours_candidate": 0.0})
    undated = 0
    for t in valid:
        by_month[month(t.get("date"))] += num(t.get("unit_amount"))
        day = business_day(t.get("date"))
        if day:
            by_day[day]["parts"] += 1
            by_day[day]["hours_candidate"] += num(t.get("unit_amount"))
        else:
            undated += 1
    complete = ok_tasks and ok_hours
    cards = [
        {"code": "assigned_tasks", "label": "Tareas asignadas / visibles", "value": len(tasks), "unit": "tareas"},
        {"code": "done_tasks", "label": "Tareas en estado hecho", "value": states["1_done"], "unit": "tareas"},
        {"code": "in_progress_tasks", "label": "Tareas en curso", "value": states["01_in_progress"], "unit": "tareas"},
        {"code": "timesheet_lines", "label": "Partes con empleado", "value": len(valid), "unit": "partes"},
        {"code": "candidate_logged_hours", "label": "Horas registradas (candidatas)", "value": round(sum(num(t.get("unit_amount")) for t in valid), 2), "unit": "h", "provisional": True},
    ]
    warnings = ["Las tareas asignadas y las horas realizadas son métricas distintas; no se atribuyen horas por ser responsable.",
                "Las horas requieren verificar su interpretación en el piloto REM-01.",
                "Los estados Kanban y los cierres históricos requieren configuración y snapshots."]
    if assignee and not employee:
        warnings.append("La tarjeta filtra tareas por usuario, pero los partes no por empleado; establece employee_id para comparativas individuales.")
    if not complete:
        warnings.append("Extracción incompleta.")
    if undated:
        warnings.append(f"{undated} partes con empleado sin fecha interpretable: excluidos SOLO de comparativas por fecha.")
    return summary("remote_work", cards,
                   series=[{"period": m, "hours_candidate": round(v, 2)} for m, v in sorted(by_month.items())],
                   warnings=warnings, complete=complete,
                   daily=[{"date": d, "parts": v["parts"], "hours_candidate": round(v["hours_candidate"], 4)}
                          for d, v in sorted(by_day.items())], undated=undated)


EXTRACTORS = {"ecommerce": ecommerce, "installations": installations, "remote_work": remote_work}


def extract(kind, reader, company_id=None, options=None):
    if kind not in EXTRACTORS:
        raise OdooError("Tipo de control desconocido")
    return EXTRACTORS[kind](reader, company_id, options)
