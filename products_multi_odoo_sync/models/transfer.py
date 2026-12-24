"""Adapter from the current user's ORM records to a portable product snapshot."""
from ..engine import (NAME_LANG, TEMPLATE, VARIANT, IMAGE, SELLER, Issue, check_skus, remove, error_text)
from ..catalog import Catalog

BASIC = ['name', 'active', 'sale_ok', 'purchase_ok', 'is_favorite', 'description',
         'description_sale', 'description_purchase', 'invoice_policy', 'x_url', 'x_almacen_local']
WEB = ['out_of_stock_message', 'allow_out_of_stock_order', 'show_availability', 'available_threshold']
MEDIA = ['image_1920'] + ['x_icono%d' % n for n in range(1, 9)]


def path(record):
    parts = []
    while record:
        parts.append(record.name)
        record = record.parent_id
    return list(reversed(parts))


def scalar(value):
    if isinstance(value, bytes):
        return value.decode('ascii')
    return False if value is None else value


def source_value(record, model, key):
    try:
        return scalar(record[key])
    except Exception as exc:
        raise Issue(f'Lectura en origen · {model} · Campo {key}. {error_text(exc)}') from None


def unit(record):
    return {'name': record.name, 'category': record.category_id.name, 'factor': record.factor}


def gallery(p, variants):
    if IMAGE not in p.env:
        return None
    model = p.env[IMAGE]
    domain = [('product_tmpl_id', '=', p.id)]
    if 'product_variant_id' in model._fields:
        domain = ['|'] + domain + [('product_variant_id', 'in', variants.ids)]
    rows = model.search(domain)
    if set(rows.ids) != set(model.sudo().search(domain).ids):
        raise Issue('Visibilidad parcial de la galería.')
    return [dict(local_id=str(r.id), variant=r.product_variant_id.id if 'product_variant_id' in r._fields else False,
                 name=r.name, image_1920=source_value(r, IMAGE, 'image_1920'), video_url=r.video_url or False,
                 sequence=r.sequence) for r in rows]


def vendors(p, company, excluded, language):
    model = p.env[SELLER]
    domain = [('product_tmpl_id', '=', p.id), ('company_id', 'in', [False, company.id])]
    if 'active' in model._fields:
        domain.append(('active', '=', True))
    rows = model.search(domain)
    if set(rows.ids) != set(model.sudo().search(domain).ids):
        raise Issue('Visibilidad parcial de las tarifas de proveedores.')
    result = []
    for r in rows:
        if r.partner_id.id in excluded:
            continue
        content = r.with_context(lang=language)
        vals = {k: source_value(content, SELLER, k) for k in ('price','product_code','product_name','min_qty',
                'delay','sequence','discount') if k in r._fields}
        vals.update(date_start=str(r.date_start) if r.date_start else False,
                    date_end=str(r.date_end) if r.date_end else False)
        result.append(dict(local_id=str(r.id), supplier=r.partner_id.id,
            vat=r.partner_id.vat or False, name=r.partner_id.name, variant=r.product_id.id,
            currency=r.currency_id.name, specific=bool(r.company_id), vals=vals))
    return result


def snapshot(p, target, company):
    # Relational names, including variant keys, follow the same locale as remote searches.
    p = p.with_context(lang=NAME_LANG)
    company = company.with_context(lang=NAME_LANG)
    content = p if target.language == NAME_LANG else p.with_context(lang=target.language)
    variants = p.env[VARIANT].search([('product_tmpl_id', '=', p.id)])
    data = dict(name=content.name, lookup_name=p.name, type=p.type, shared=not p.company_id,
        category=path(p.categ_id), unit=unit(p.uom_id), purchase_unit=unit(p.uom_po_id),
        price=p.list_price, currency=company.currency_id.name, variants=[], attributes=[],
        values={}, relations={}, groups={}, warnings=[], gallery=None, vendors=None)
    if p.type == 'combo':
        raise Issue('Producto combinado. Revise los componentes manualmente.')
    for v in variants:
        vals = dict(default_code=v.default_code, barcode=v.barcode or False, active=v.active)
        if target.costs:
            vals['standard_price'] = v.standard_price
        if target.images and 'image_variant_1920' in v._fields:
            vals['image_variant_1920'] = source_value(v, VARIANT, 'image_variant_1920')
        data['variants'].append(dict(local_id=v.id,
            combination=sorted((x.attribute_id.name, x.product_attribute_value_id.name)
                               for x in v.product_template_attribute_value_ids
                               if x.attribute_id.create_variant != 'no_variant'), **vals))
    codes = check_skus(data['variants'])
    all_variants = variants.sudo()
    if (all_variants.search_count([('default_code', 'in', codes)]) != len(codes) or
            all_variants.search_count([('product_tmpl_id', '=', p.id)]) != len(variants)):
        raise Issue('Referencia duplicada en origen o acceso parcial a variantes.')
    keys = list(BASIC)
    if target.images:
        keys += MEDIA
    if target.web:
        keys += WEB
    if target.publish_web:
        keys.append('is_published')
    if 'is_storable' in p._fields:
        keys.append('is_storable')
    for key in keys:
        if key not in p._fields:
            continue
        f = p._fields[key]
        if f.type == 'many2one':
            data['relations'][key] = (f.comodel_name, p[key].name if p[key] else False)
        elif f.type in ('one2many', 'many2many', 'reference'):
            data['warnings'].append('Tipo personalizado no admitido: ' + key)
        else:
            data['values'][key] = source_value(content, TEMPLATE, key)
    if 'product_brand_id' in p._fields:
        data['relations']['product_brand_id'] = (p._fields['product_brand_id'].comodel_name,
                                                  p.product_brand_id.name or False)
    if 'product_tag_ids' in p._fields:
        data['groups']['product_tag_ids'] = [[t.name] for t in p.product_tag_ids]
    if target.web and 'public_categ_ids' in p._fields:
        data['groups']['public_categ_ids'] = [path(c) for c in p.public_categ_ids]
    for line in p.attribute_line_ids:
        if 'active' in line._fields and not line.active:
            continue
        a = line.attribute_id
        prices = {x.product_attribute_value_id.id: x.price_extra
                  for x in line.product_template_value_ids if x.ptav_active}
        data['attributes'].append(dict(name=a.name, mode=a.create_variant, display=a.display_type,
            values=[(v.name, prices.get(v.id, 0.0)) for v in line.value_ids]))
    if target.vendors:
        try:
            data['vendors'] = vendors(p, company, target.excluded_ids.ids, target.language)
        except Exception as exc:
            data['warnings'].append('Proveedores: ' + error_text(exc))
    if target.gallery:
        try:
            data['gallery'] = gallery(p, variants)
        except Exception as exc:
            data['warnings'].append('Galería: ' + error_text(exc))
    return data


class Transfer:
    def __init__(self, job, local):
        self.target = job.target_id
        self.client = self.target._client()
        self.links = job.env['opos.link']
        self.preview = job.run_id.preview
        self.allow_recreate = job.run_id.mode == 'single' and not job.run_id.automatic
        self.company = local.env.company
        content = (self.client if self.target.language == NAME_LANG
                   else self.client.with_language(self.target.language))
        self.catalog = Catalog(self.client, self.target, self.preview, self.links, content_client=content,
                               seed_optima=self.target._optima_enabled())
        self.label = False

    def link(self, pid):
        return self.links.search([('target_id', '=', self.target.id), ('source_id', '=', pid)], limit=1)

    def send(self, p):
        p = p.with_context(prefetch_fields=False)
        self.label = p.default_code or p.name
        try:
            data = snapshot(p, self.target, self.company)
            self.label = ', '.join(check_skus(data['variants']))[:250]
        except Issue:
            raise
        except Exception as exc:
            raise Issue('Preparar producto de origen · product.template. ' + error_text(exc)) from None
        try:
            return self.catalog.send(p.id, data, self.link(p.id), allow_recreate=self.allow_recreate)
        except Issue:
            raise
        except Exception as exc:
            raise Issue('Sincronizar producto · product.template. ' + error_text(exc)) from None

    def delete(self, pid):
        link = self.link(pid)
        if link:
            self.label = ', '.join(link.codes or [])[:250]
        result = remove(self.client, link, self.preview)
        if not self.preview and link:
            link.unlink()
        return result
