"""Plan changes without writing. Both local ORM and remote XML-RPC use the same rules."""
from collections import defaultdict
from html import unescape
import math
import re
from .rpc import Issue
from .messages import MSG_MADRID, MSG_BULGARIA, MSG_PROX, OUT_OF_STOCK_MSG, NO_STOCK_MSG, NOTA_INTERNA
from .workbook import sku

P = 'product.product'
T = 'product.template'
I = 'product.image'
ES, BG, LOCAL = 'x_transit_stock_custom', 'x_almacen1_custom', 'x_almacen_local'
NOTICE_BRAND_ID = 2
EMPTY_FORMATTING = re.compile(r'</?(?:p|div|span|br|b|i|u|strong|em|font)\b[^>]*>', re.I)
TITLE = 'PRODUCTO DESCATALOGADO'
BASIC = ['name', 'allow_out_of_stock_order', 'out_of_stock_message', 'x_icono8']
EXTRA = ['description', 'available_threshold', 'show_availability']
PREFIX = re.compile(r'^\[[A-Za-z]{2}([^\]]*)\]')


def chunks(rows, n=500):
    for start in range(0, len(rows), n):
        yield rows[start:start+n]


def rel(value):
    return value[0] if isinstance(value, (tuple, list)) else value


def stock_index(rows, where, *, available_only=False, field="qty_available"):
    values = {}
    for row in rows:
        code = sku(row['default_code'])
        if not code:
            continue
        if available_only and not row['active']:
            continue
        value = row[field] or 0
        if not isinstance(value, (int, float)) or not math.isfinite(value):
            raise Issue(f'{where}. Stock no válido para {code}.')
        if available_only and value <= 0:
            continue
        if code in values:
            raise Issue(f'{where}. Hay varias variantes con la referencia {code}. Revise los duplicados.')
        values[code] = value
    return values


def saved_stock(db):
    # product.product also exposes template fields through delegated inheritance.
    db.require(P, ['default_code', LOCAL])
    rows = db.find(P, db.scope() + [('default_code', '!=', False)], ['default_code', LOCAL])
    saved = stock_index(rows, 'Stock Alicante de OSE', field=LOCAL)
    if not saved:
        raise Issue('No se pudo verificar el Stock Alicante de OSE. Se detiene el envío a los destinos.')
    return saved


def quantities(ose, legacy):
    if not ose:
        raise Issue('OSE no ha devuelto referencias. Revise permisos y compañía.')
    return {code: qty + legacy.get(code, 0) for code, qty in ose.items()}


def commercial_values(code, row, result):
    vals = {}
    prefix = result['prefixes'].get(code)
    name = row['name'] or ''
    discontinued = False
    if prefix and '**' not in name and 'VQ226' not in name:
        updated = PREFIX.sub(lambda m: '[' + prefix + m[1] + ']', name)
        if updated != name:
            vals['name'] = updated
            vals['allow_out_of_stock_order'] = prefix != 'VZ'
            if prefix == 'VZ' and not row['x_icono8']:
                discontinued = True
                vals.update(description=NOTA_INTERNA, available_threshold=100000,
                            show_availability=True, out_of_stock_message=OUT_OF_STOCK_MSG)
    madrid, bulgaria, _ = result['stock'].get(code, (0, 0, ''))
    if madrid > 0:
        vals.update(out_of_stock_message=MSG_MADRID, allow_out_of_stock_order=True)
    elif bulgaria > 0:
        vals.update(out_of_stock_message=MSG_BULGARIA, allow_out_of_stock_order=True)
    elif code in result['upcoming']:
        vals.update(out_of_stock_message=MSG_PROX, allow_out_of_stock_order=False)
    return {k: v for k, v in vals.items() if row.get(k) != v}, discontinued


def build_plan(variants, templates, vtac, result, stock_fields):
    """Plan one write per distinct value set. Never let a variant overwrite its siblings."""
    referenced, families = {}, defaultdict(list)
    for row in variants:
        code = sku(row['default_code'])
        tid = rel(row['product_tmpl_id'])
        families[tid].append(row)
        if code:
            if code in referenced:
                raise Issue(f'Referencia duplicada en destino ({code}). Revise las variantes.')
            referenced[code] = row
    if not set(referenced).intersection(result['stock']):
        raise Issue('No se encontró ninguna referencia común. Revise la compañía y los documentos.')
    grouped = defaultdict(list)
    warnings = []
    def add(model, rid, vals, icon=False):
        if vals or icon:
            grouped[model, tuple(sorted(vals.items())), icon].append(rid)
    for tid, siblings in families.items():
        template = templates.get(tid)
        if not template:
            raise Issue(f'No se pudo leer la plantilla ID {tid}.')
        edits = []
        for row in siblings:
            code = sku(row['default_code'])
            desired = {}
            if tid in vtac and template['active']:
                desired.update({ES: 0, BG: 0})
                if not result.get('mirror'):
                    desired[LOCAL] = 0
            if code in result['local']:
                desired[LOCAL] = result['local'][code]
            if code in result['stock'] and row['active']:
                desired[ES], desired[BG] = result['stock'][code][:2]
            variant_values, shared = {}, {}
            for field, value in desired.items():
                target = template if stock_fields[field] == T else row
                if (target.get(field) or 0) != value:
                    (shared if target is template else variant_values)[field] = value
            values, icon = ({}, False)
            if row['active'] and template['active']:
                values, icon = commercial_values(code, template, result)
            shared.update(values)
            edits.append((row['id'], variant_values, shared, icon))
        if any(edit[2:] != edits[0][2:] for edit in edits):
            warnings.append(str(tid))
            continue
        for rid, vals, _, _ in edits:
            add(P, rid, vals)
        add(T, tid, edits[0][2], edits[0][3])
    plan = []
    for (model, fields, icon), ids in grouped.items():
        for group in chunks(ids, 15 if icon else 250):
            plan.append(dict(model=model, ids=group, values=dict(fields), icon=icon))
    return plan, warnings


def replaceable_message(value):
    if not value:
        return True
    # Ignore empty editor markup, but keep non-text content such as an image.
    text = ' '.join(unescape(EMPTY_FORMATTING.sub('', value)).split())
    return not text or 'haga ya su pedido' in text.casefold()


def notice_candidate(row):
    return (row['active'] and rel(row['product_brand_id']) == NOTICE_BRAND_ID
            and replaceable_message(row['out_of_stock_message']))


def apply_notice(db, ids, variant_fields):
    """Check final, per-company values, including changes made since preparation."""
    domain = db.scope() + [('id', 'in', ids), ('active', '=', True),
                           ('product_brand_id', '=', NOTICE_BRAND_ID)]
    shared = [k for k in (LOCAL, BG, ES) if k not in variant_fields]
    keys = ['qty_available'] + shared
    fields = ['active', 'product_brand_id', 'out_of_stock_message'] + keys
    eligible = {r['id'] for r in db.find(T, domain, fields)
                if r['id'] in ids and notice_candidate(r) and all(r[k] == 0 for k in keys)}
    if eligible and variant_fields:
        # A template message is shared. A single stocked variant vetoes it.
        domain = db.scope() + [('product_tmpl_id', 'in', sorted(eligible)), ('active', '=', True)]
        seen = set()
        for row in db.find(P, domain, ['product_tmpl_id'] + variant_fields):
            tid = rel(row['product_tmpl_id'])
            seen.add(tid)
            if any(row[k] != 0 for k in variant_fields):
                eligible.discard(tid)
        eligible.intersection_update(seen)
    if eligible:
        db.write(T, sorted(eligible), {'out_of_stock_message': NO_STOCK_MSG})
    return len(eligible)


def prepare(db, result):
    fields = [LOCAL, ES, BG]
    meta_t = db.fields(T)
    owners = {key: T if key in meta_t else P for key in fields}
    db.require(P, ['default_code', 'product_tmpl_id', 'active'] + [k for k in fields if owners[k] == P])
    db.require(T, BASIC + EXTRA + ['product_brand_id', 'qty_available'])
    variants = db.find(P, db.scope(), ['default_code', 'product_tmpl_id', 'active'] +
                       [key for key in fields if owners[key] == P])
    template_fields = ['active', 'product_brand_id'] + [key for key in fields if owners[key] == T]
    template_fields += BASIC
    templates = {row['id']: row for row in db.find(T, db.scope(), template_fields)}
    vtac = {row['id'] for row in db.find(T, db.scope() + [('product_brand_id.name', '=', 'V-Tac')], ['id'])}
    plan, warnings = build_plan(variants, templates, vtac, result, owners)
    if any(item['icon'] for item in plan):
        db.require(I, ['product_tmpl_id', 'sequence', 'name', 'image_1920'])
    # These checks must follow every normal stock, arrival and discontinuation write.
    skipped = set(warnings)
    candidates = [tid for tid, row in templates.items()
                  if str(tid) not in skipped and notice_candidate(row)]
    variant_fields = [key for key in fields if owners[key] == P]
    for ids in chunks(candidates, 250):
        plan.append(dict(model=T, ids=ids, icon=False, values={}, notice=True,
                         variant_fields=variant_fields))
    return plan, warnings


def ensure_gallery(db, ids, image):
    by_product = defaultdict(list)
    for item in db.find(I, [('product_tmpl_id', 'in', ids)], ['name', 'sequence', 'product_tmpl_id']):
        by_product[rel(item['product_tmpl_id'])].append(item)
    new = []
    shifts = defaultdict(list)
    for tid in ids:
        gallery = by_product[tid]
        if any(item['name'] == TITLE for item in gallery):
            continue
        for item in gallery:
            shifts[(item['sequence'] or 0) + 1].append(item['id'])
        new.append(dict(product_tmpl_id=tid, name=TITLE, sequence=0, image_1920=image))
    for sequence, image_ids in shifts.items():
        db.write(I, image_ids, {'sequence': sequence})
    if new:
        db.create_images(new)


def apply(db, action, image):
    model, ids = action['model'], action['ids']
    if action.get('notice'):
        return apply_notice(db, ids, action['variant_fields'])
    vals = dict(action['values'])
    if action['icon']:
        if not image:
            raise Issue('Falta la imagen de descatalogado.')
        ensure_gallery(db, ids, image)
        vals['x_icono8'] = image
    if vals:
        db.write(model, ids, vals)
