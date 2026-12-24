"""Reconcile one product at a time. Every write goes through the preview-aware methods."""
import math
import re
from ipaddress import IPv6Address
from urllib.parse import urlsplit
from .engine import (TEMPLATE, VARIANT, LINE, IMAGE, SELLER, IDENTITY, PTAV, Issue, guard,
                     unique, choose_partner, rel, changed, check_skus, locate, error_text, set_ids, price_for,
                     operation_error, prepare_values)


OPTIMA = 'Óptima Soluciones Eficientes, S.L.'
DEFAULT_OPTIMA_EXCLUDED_DOMAIN = 'b2b.optimaluz.com'


def optima_host(value):
    """Compare hosts exactly, accepting a domain or a pasted Odoo base URL."""
    try:
        raw = (value or '').strip()
        if any(c.isspace() or ord(c) < 32 or c in '?#' for c in raw):
            raise ValueError
        parts = urlsplit(raw if '://' in raw else '//' + raw)
        if (parts.scheme not in ('', 'http', 'https') or not parts.hostname
                or parts.username is not None or parts.path not in ('', '/')
                or parts.netloc.endswith(':') or parts.port == 0):
            raise ValueError
        host = parts.hostname
        if ':' in host:
            return str(IPv6Address(host))
        host = host.encode('idna').decode('ascii').lower().removesuffix('.')
        if len(host) > 253 or not all(
                re.fullmatch(r'[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?', label)
                for label in host.split('.')):
            raise ValueError
        return host
    except (ValueError, AttributeError):
        raise Issue('Indique un dominio o una URL base sin ruta ni credenciales.') from None


def optima_enabled(destination_url, excluded_domain):
    return optima_host(destination_url) != optima_host(excluded_domain)


def optima_partner(client):
    scope = vendor_scope(client) + [('parent_id', '=', False)]
    matches = set()
    for name in (OPTIMA, OPTIMA.rstrip('.')):
        rows = client.find('res.partner', scope + [('name', '=ilike', name)], ['id'], 11)
        matches.update(row['id'] for row in rows)
    if not matches:
        raise Issue('Falta el proveedor activo %s en destino. Revise Contactos en la compañía ID %s.'
                    % (OPTIMA, client.company))
    if len(matches) > 1:
        raise Issue('Varios contactos de Óptima en destino (ID %s). Revise antes del alta.'
                    % ', '.join(str(i) for i in sorted(matches)[:10]))
    return next(iter(matches))


def vendor_scope(client):
    return [('active', '=', True), ('company_id', 'in', [False, client.company])]


def verified_vendor(client, source_id, vat, remote_id):
    """An explicit selection must still match the active root contact and VAT."""
    if vat and remote_id > 0:
        domain = vendor_scope(client) + [
            ('id', '=', remote_id), ('vat', '=', vat), ('parent_id', '=', False)]
        rows = client.find('res.partner', domain, ['id'], 1)
        if rows and rows[0]['id'] == remote_id:
            return rows[0]
    raise Issue('Proveedor de origen ID %s. Revise la equivalencia con el contacto ID %s '
                'de destino. Debe estar activo, sin empresa matriz, con el mismo NIF y '
                'disponible para la compañía.' % (source_id, remote_id))


class Catalog:
    def __init__(self, client, target, preview, links, seed_optima=False, content_client=None):
        self.c, self.t, self.preview, self.links = client, target, preview, links
        self.content = content_client or client
        self.memo = {}
        self.seed_optima = seed_optima
        self.vendor_map = {m.partner_id.id: m.remote_id for m in target.vendor_match_ids} if target.vendors else {}
        self.virtual = 0

    def _payload(self, model):
        # Gallery titles and catalogue labels are lookup keys. Keep them in Spanish.
        return self.content if model in (TEMPLATE, SELLER) else self.c

    def create(self, model, vals):
        vals = prepare_values('Alta', model, vals, self.preview)
        if self.preview:
            self.virtual -= 1
            return self.virtual
        try:
            return self._payload(model).create(model, vals)
        except Exception as exc:
            raise operation_error(exc, 'Alta', model, vals) from None

    def write(self, model, rid, vals):
        if not vals:
            return
        vals = prepare_values('Actualización', model, vals, self.preview)
        if not self.preview:
            try:
                self._payload(model).write(model, rid, vals)
            except Exception as exc:
                raise operation_error(exc, 'Actualización', model, vals, rid) from None

    def resolve(self, model, name, extra=(), create=False, values=None):
        key = (model, name, repr(extra))
        if key in self.memo:
            return self.memo[key]
        domain = [('name', '=', name)] + list(extra)
        rows = self.c.find(model, domain, ['id'])
        row = unique(rows, model + ' / ' + str(name))
        if row:
            rid = row['id']
        elif create:
            rid = self.create(model, dict(values or {}, name=name))
            self.notes.append('Alta de ' + model)
        else:
            raise Issue('Falta equivalencia en %s para %s.' % (model, name))
        self.memo[key] = rid
        return rid

    def category(self, model, parts):
        parent = False
        for part in parts:
            parent = self.resolve(model, part, [('parent_id', '=', parent)])
        if not parent:
            raise Issue('Falta la categoría de origen.')
        return parent

    def unit(self, data):
        key = ('uom', repr(data))
        if key not in self.memo:
            rows = self.c.find('uom.uom', [('name', '=', data['name']), ('active', '=', True),
                ('category_id.name', '=', data['category'])], ['factor'])
            row = unique(rows, 'unidad de medida')
            if not row or not math.isclose(data['factor'], row['factor'], rel_tol=1e-8):
                raise Issue('Unidad de medida o factor sin equivalencia. Revise las unidades.')
            self.memo[key] = row['id']
        return self.memo[key]

    def values(self, data, row):
        meta = self.c.fields(TEMPLATE)
        vals = dict(type=data['type'], categ_id=self.category('product.category', data['category']),
                    uom_id=self.unit(data['unit']), uom_po_id=self.unit(data['purchase_unit']))
        if not row:
            vals['company_id'] = False if data['shared'] else self.c.company
        if data['currency'] != self.c.currency and (self.t.costs or self.t.price_mode != 'local'
                or any(price for attr in data['attributes'] for _, price in attr['values'])):
            raise Issue('Monedas de compañía diferentes. No se convierten importes automáticamente.')
        price = price_for(self.t.price_mode, not row, data['price'])
        if price is not None:
            vals['list_price'] = price
        for key, value in data['values'].items():
            if key not in meta or meta[key].get('type') in ('many2one', 'many2many', 'one2many', 'reference'):
                self.warnings.append('Campo ausente o incompatible: ' + key)
                continue
            vals[key] = value
        if not row and self.t.web and self.t.legacy_stock:
            for k, v in [('show_availability', True), ('available_threshold', 100000.0)]:
                if k in meta:
                    vals[k] = v
        for key, (model, name) in data['relations'].items():
            if meta.get(key, {}).get('relation') != model or meta[key]['type'] != 'many2one':
                self.warnings.append('Relación incompatible: ' + key)
                continue
            try:
                vals[key] = self.resolve(model, name, create=key == 'product_brand_id') if name else False
            except Issue as exc:
                self.warnings.append(str(exc))
        for key, groups in data['groups'].items():
            model = 'product.tag' if key == 'product_tag_ids' else 'product.public.category'
            if meta.get(key, {}).get('relation') != model:
                self.warnings.append('Relación no instalada: ' + key)
                continue
            try:
                ids = [self.resolve(model, parts[0], create=True) if model == 'product.tag'
                       else self.category(model, parts) for parts in groups]
                vals[key] = set_ids(ids)
            except Issue as exc:
                self.warnings.append(str(exc))
        return vals

    def attributes(self, attrs, rid):
        old = self.c.find(LINE, [('product_tmpl_id', '=', rid), ('active', '=', True)],
                          ['attribute_id', 'value_ids'], 0) if rid else []
        active = {rel(line['attribute_id']): line for line in old}
        if len(active) != len(old):
            raise Issue('Hay líneas de atributo duplicadas en destino.')
        commands, options, extra = [], {}, {}
        if len({a['name'] for a in attrs}) != len(attrs):
            raise Issue('Hay nombres de atributo repetidos en origen.')
        for attr in attrs:
            name, mode = attr['name'], attr['mode']
            if not attr['values'] or len({v for v, _ in attr['values']}) != len(attr['values']):
                raise Issue('Atributo sin valores o valores ambiguos en origen.')
            a = unique(self.c.find('product.attribute', [('name', '=', name)], ['create_variant']), name)
            if a and a['create_variant'] != mode:
                raise Issue('Modo de creación de variantes incompatible para ' + name)
            if not a:
                aid = self.create('product.attribute', dict(name=name, create_variant=mode,
                                                             display_type=attr['display']))
            else:
                aid = a['id']
            line = active.pop(aid, None)
            ids = []
            for value, price in attr['values']:
                vid = self.resolve('product.attribute.value', value, [('attribute_id', '=', aid)],
                                   create=True, values={'attribute_id': aid})
                ids.append(vid)
                if mode != 'no_variant':
                    options[(name, value)] = vid
                extra[vid] = price
            if line:
                if set(line['value_ids']) - set(ids):
                    raise Issue('Retirar valores podría eliminar variantes. Revise ' + name + ' en destino.')
                if set(ids) != set(line['value_ids']):
                    commands.append([1, line['id'], {'value_ids': set_ids(ids)}])
            else:
                if rid and mode != 'no_variant' and len(ids) > 1:
                    raise Issue('Añadir este eje puede sustituir variantes existentes. Revise ' + name + '.')
                commands.append([0, 0, dict(attribute_id=aid, value_ids=set_ids(ids))])
        if active:
            raise Issue('El destino tiene atributos adicionales. Revise las variantes antes de continuar.')
        return commands, options, extra

    def variants(self, data, rid, options, extra, structural):
        source = data['variants']
        keyed = {}
        for v in source:
            try:
                sig = tuple(sorted(options[tuple(item)] for item in v['combination']))
            except KeyError:
                raise Issue('Combinación de atributos incompleta en origen.') from None
            if sig in keyed:
                raise Issue('Variantes de origen ambiguas. Revise atributos y referencias.')
            keyed[sig] = v
        if self.preview and (rid < 0 or structural):
            for v in source:
                prepare_values('Comprobar variante', VARIANT,
                               {k: val for k, val in v.items() if k not in ('local_id', 'combination')}, True)
            if structural:
                self.notes.append('Comprobar combinaciones generadas tras guardar')
            return {v['local_id']: -(i+1) for i, v in enumerate(source)}
        ptavs = self.c.find(PTAV, [('product_tmpl_id', '=', rid), ('ptav_active', '=', True)],
                            ['product_attribute_value_id', 'price_extra'], 0) if extra else []
        ptav_map = {r['id']: rel(r['product_attribute_value_id']) for r in ptavs}
        if set(extra) != set(ptav_map.values()):
            raise Issue('El destino no generó todos los valores de la plantilla.')
        keys = [k for k in source[0] if k not in ('local_id', 'combination')]
        missing = [k for k in keys if k not in self.c.fields(VARIANT)]
        if missing:
            raise Issue('Faltan campos de variante: ' + ', '.join(missing))
        rows = self.c.find(VARIANT, [('product_tmpl_id', '=', rid)],
                           ['product_template_attribute_value_ids'] + keys, 0)
        pairs, ids = [], {}
        for row in rows:
            signature = tuple(sorted(ptav_map.get(i, -1) for i in row['product_template_attribute_value_ids']))
            v = keyed.pop(signature, None)
            if not v:
                raise Issue('Hay variantes adicionales, archivadas o incompatibles en destino.')
            ids[v['local_id']] = row['id']
            vals = {k: v[k] for k in keys}
            if row['default_code'] != v['default_code'] and row['default_code'] in self.codes:
                raise Issue('Intercambio de referencias entre variantes. Revise antes de actualizar.')
            pairs.append((row['id'], changed(vals, row, VARIANT)))
        if keyed:
            raise Issue('Faltan variantes generadas en destino. Revise combinaciones y variantes dinámicas.')
        for r in ptavs:
            changes = changed({'price_extra': extra[ptav_map[r['id']]]}, r, PTAV)
            if changes and self.t.price_mode != 'local':
                self.write(PTAV, r['id'], changes)
                self.notes.append('Suplemento de atributo')
        for vid, changes in pairs:
            if changes:
                self.write(VARIANT, vid, changes)
                self.notes.append('Variante ' + str(vid) + ': ' + ', '.join(sorted(changes)))
        return ids

    def supplier(self, line):
        source_id = line['supplier']
        key = ('vendor', source_id, line['vat'], line['name'])
        if key in self.memo:
            return self.memo[key]
        if source_id in self.vendor_map:
            row = verified_vendor(self.c, source_id, line['vat'], self.vendor_map[source_id])
        else:
            row = choose_partner(
                self.c, vendor_scope(self.c) + [('parent_id', '=', False)],
                line['name'], line['vat'], ['name', 'vat'],
                'Proveedor de origen ID %s' % source_id,
                'Revise el contacto o configure Equivalencias de proveedores en este destino.')
        if not row:
            raise Issue('Proveedor local %s sin equivalencia. Sincronice primero el contacto.' % line['supplier'])
        self.memo[key] = row['id']
        return row['id']

    def child_values(self, model, item, rid, variants):
        variant = variants.get(item['variant'], False)
        if item['variant'] and not variant:
            raise Issue('No se pudo identificar la variante de una línea.')
        meta = self.c.fields(model)
        if model == SELLER:
            vals = dict(item['vals'], product_tmpl_id=rid, product_id=variant,
                        partner_id=self.supplier(item),
                        currency_id=self.resolve('res.currency', item['currency'], [('active', '=', True)]),
                        company_id=self.c.company if item['specific'] else False)
            keys = ('partner_id','product_id','min_qty','currency_id','company_id','date_start','date_end')
        else:
            vals = {key: item[key] for key in ('name','sequence','image_1920','video_url')}
            vals['product_tmpl_id'] = rid
            if 'product_variant_id' in meta:
                vals['product_variant_id'] = variant
            elif variant:
                raise Issue('Galería de variante no disponible en destino.')
            keys = ('name', 'sequence', 'product_variant_id')
        missing = set(vals) - set(meta)
        if missing:
            raise Issue('Faltan campos en %s: %s.' % (model, ', '.join(sorted(missing))))
        return vals, tuple(k for k in keys if k in vals)

    def optima_plan(self, data):
        if 'optima_vendor' not in self.memo:
            self.memo['optima_vendor'] = optima_partner(self.c)
        return dict(partner=self.memo['optima_vendor'], ids=[], multi=len(data['variants']) > 1,
                    pending=[v['local_id'] for v in data['variants']])

    def verify_optima(self, rid, line_id, vals):
        fields = ['product_tmpl_id', 'product_id', 'partner_id', 'company_id',
                  'product_name', 'product_code', 'min_qty', 'price']
        row = self.content.one(SELLER, line_id, fields)
        if not row:
            raise Issue(f'Óptima. No se pudo releer la tarifa ID {line_id} en la plantilla {rid}.')
        different = changed({key: vals[key] for key in fields}, row, SELLER)
        if different:
            raise Issue(f'Óptima. La tarifa ID {line_id} se guardó con diferencias en '
                        + ', '.join(sorted(different)) + '. Revise la línea en destino.')
        self.verify_purchase_tab(rid, [line_id])

    def verify_purchase_tab(self, rid, ids):
        if 'seller_ids' in self.c.fields(TEMPLATE):
            row = self.c.one(TEMPLATE, rid, ['seller_ids'])
            if not row or not set(ids).intersection(row.get('seller_ids') or []):
                raise Issue(f'Óptima. La tarifa existe pero no figura en seller_ids de la plantilla {rid}. '
                            f'Revise la compañía de destino (ID {self.c.company}) y la pestaña Compra.')

    def finish_optima(self, data, rid, variants, link, state):
        """Finish initial lines only. These IDs are never owned by source tariff cleanup."""
        company, partner = self.c.company, state['partner']
        codes = {v['local_id']: v['default_code'] for v in data['variants']}
        if rid > 0:
            domain = [('product_tmpl_id', '=', rid), ('partner_id', '=', partner),
                      ('company_id', 'in', [False, company]), ('min_qty', '=', 1),
                      ('date_start', '=', False), ('date_end', '=', False)]
            existing = self.c.find(SELLER, domain, ['product_id'], 0)
        else:
            existing = [v for v in self.planned_sellers if v['partner_id'] == partner
                        and v['min_qty'] == 1 and not v.get('date_start') and not v.get('date_end')]
        for source in list(state['pending']):
            if source not in variants:
                raise Issue('Cambió una variante pendiente del alta de Óptima. Revise sus tarifas.')
            variant = variants[source] if state['multi'] else False
            matches = [r for r in existing if rel(r['product_id']) in (False, variants[source])]
            if matches:
                ids = [r['id'] for r in matches] if not self.preview else []
                if rid > 0:
                    self.verify_purchase_tab(rid, [r['id'] for r in matches])
                self.notes.append('Tarifa de Óptima existente conservada para ' + codes[source])
            else:
                vals = dict(product_tmpl_id=rid, product_id=variant, partner_id=partner,
                            company_id=company, product_name=data['name'], product_code=codes[source],
                            min_qty=1.0, price=0.0, date_start=False, date_end=False,
                            currency_id=self.resolve('res.currency', self.c.currency, [('active', '=', True)]))
                ids = [self.create(SELLER, vals)]
                note = 'Tarifa inicial de Óptima a 0 para ' + codes[source]
                if not self.preview:
                    self.verify_optima(rid, ids[0], vals)
                    note += f" · Verificada en destino (tarifa ID {ids[0]}, compañía ID {company})"
                else:
                    note += ' · Simulación'
                self.notes.append(note)
            if not self.preview:
                state = dict(state, ids=sorted(set(state['ids'] + ids)),
                             pending=[i for i in state['pending'] if i != source])
                # Keep the protected tariff out of the mappings owned by B2B.
                mappings = dict(link.children or {}, optima=state)
                if SELLER in mappings:
                    mappings[SELLER] = {k: v for k, v in mappings[SELLER].items() if v['id'] not in ids}
                link.children = mappings

    def children(self, model, items, rid, variants, link):
        if items is None:
            return
        mappings = dict(link.children or {}) if link else {}
        old = dict(mappings.get(model, {}))
        optima = mappings.get('optima', {}) if model == SELLER else {}
        protected = set(optima.get('ids', []))
        if not items and not old:
            return
        excluded = set(self.t.excluded_ids.ids) if model == SELLER else set()
        label = 'Tarifa' if model == SELLER else 'Galería'
        used = {value['id']: key for key, value in old.items()}
        present = {x['local_id'] for x in items}
        next_map = dict(old)
        failed = False
        seen = set()
        for item in items:
            key = item['local_id']
            try:
                vals, keys = self.child_values(model, item, rid, variants)
                if (optima and rid > 0 and key not in old and vals['partner_id'] == optima['partner']
                        and vals['min_qty'] == 1 and not vals['date_start'] and not vals['date_end']):
                    # A general tariff can cover the same variant as a specific one.
                    # Never adopt this destination's protected price as a source tariff.
                    # A destination automation or an interrupted initial RPC can
                    # already have added the line before we could record its ID.
                    ids = [] if optima['pending'] else [('id', 'in', sorted(protected))]
                    candidates = self.c.find(SELLER, ids + [
                        ('product_tmpl_id', '=', rid),
                        ('partner_id', '=', vals['partner_id']), ('min_qty', '=', 1),
                        ('company_id', 'in', [False, self.c.company]), ('currency_id', '=', vals['currency_id']),
                        ('date_start', '=', False), ('date_end', '=', False)], ['product_id'], 0)
                    if any(not optima['multi'] or rel(r['product_id']) in (False, vals['product_id'])
                           for r in candidates):
                        continue
                signature = tuple(vals[k] for k in keys)
                if signature in seen and key not in old:
                    raise Issue('Líneas indistinguibles en origen.')
                seen.add(signature)
                domain = [('product_tmpl_id', '=', rid)]
                if key in old:
                    domain.append(('id', '=', old[key]['id']))
                else:
                    domain += [(k, '=', vals[k]) for k in keys]
                row = unique(self._payload(model).find(
                    model, domain, list(vals) + ['create_date']), label) if rid > 0 else None
                if key in old and (not row or row['create_date'] != old[key]['stamp']):
                    raise Issue('Línea vinculada ausente o sustituida.')
                if (model == SELLER and key in old and old[key].get('supplier') == item['supplier']
                        and rel(row['partner_id']) != vals['partner_id']):
                    raise Issue('La tarifa vinculada pertenece a otro contacto. '
                                'Revise la equivalencia antes de cambiar de proveedor.')
                if row and row['id'] in protected:
                    # This is a local price, even if a matching source tariff appears later.
                    continue
                if row and used.get(row['id'], key) != key:
                    raise Issue('La línea remota pertenece a otra línea de origen.')
                if row:
                    cid = row['id']
                    delta = changed(vals, row, model)
                    if delta:
                        self.write(model, cid, delta)
                        self.notes.append(label + ' modificada')
                else:
                    cid = self.create(model, vals)
                    self.notes.append(label + ' añadida')
                    if not self.preview:
                        row = self.c.one(model, cid, ['create_date'])
                if self.preview and model == SELLER:
                    self.planned_sellers.append(vals)
                used[cid] = key
                if not self.preview:
                    if not row or not row['create_date']:
                        raise Issue('No se pudo verificar el alta de la línea.')
                    next_map[key] = dict(id=cid, stamp=row['create_date'], supplier=item.get('supplier'),
                                         identity={k: vals[k] for k in keys})
            except Exception as exc:
                self.warnings.append(label + ' ' + key + ': ' + error_text(exc))
                failed = True
        if self.t.clean_lines and not failed:
            for key, saved in old.items():
                if key in present or saved.get('supplier') in excluded or saved['id'] in protected:
                    continue
                identity = saved['identity']
                row = self.c.one(model, saved['id'], ['product_tmpl_id','create_date'] + list(identity))
                if (not row or rel(row['product_tmpl_id']) != rid or saved['stamp'] != row['create_date']
                        or changed(identity, row, model)):
                    self.warnings.append('Retirada bloqueada. Revise la línea ' + key + ' de ' + model)
                    continue
                if not self.preview:
                    if not self.c.call(model, 'unlink', [[row['id']]]):
                        raise Issue('No se pudo retirar la línea vinculada.')
                    next_map.pop(key, None)
                self.notes.append(label + ' retirada')
        if not self.preview and old != next_map:
            mappings[model] = next_map
            link.children = mappings

    def send(self, pid, data, link, *, allow_recreate=False):
        self.notes, self.warnings = [], list(data['warnings'])
        self.planned_sellers = []
        self.codes = check_skus(data['variants'])
        row = locate(self.c, self.codes, link, data.get('lookup_name', data['name']),
                     allow_recreate=allow_recreate)
        # Keep the old link intact until the destination confirms the new template.
        # Neither the preview nor the new product may reuse obsolete child IDs.
        previous = link if link and not row else None
        if previous:
            self.notes.append(f'Plantilla anterior ID {previous.remote_id} eliminada en destino')
            link = None
        rid = row['id'] if row else False
        if row and not link and self.links.search_count([('target_id', '=', self.t.id), ('remote_id', '=', rid)]):
            raise Issue('La plantilla remota está vinculada a otro origen.')
        if row and not link:
            self.notes.append('Vinculación a plantilla %s' % rid)
        if not row:
            expected = 1
            for attr in data['attributes']:
                if attr['mode'] == 'dynamic':
                    raise Issue('Variantes dinámicas. Prepare la plantilla en destino antes de vincularla.')
                if attr['mode'] == 'always':
                    expected *= len(attr['values'])
            if expected != len(self.codes):
                raise Issue('Combinaciones excluidas o incompletas. Revise la plantilla antes del alta.')
        optima = (link.children or {}).get('optima') if link else None
        if not row and self.seed_optima:
            # Resolve the supplier before creating the template. An interrupted create
            # can retry only the initial references, never add lines to unrelated products.
            optima = self.optima_plan(data)
        elif not row:
            self.notes.append('Tarifa adicional de Óptima omitida por el dominio del destino.')
        elif self.seed_optima and optima and optima['pending']:
            if self.optima_plan(data)['partner'] != optima['partner']:
                raise Issue('Ha cambiado el contacto de Óptima. Revise las tarifas pendientes del alta.')
        vals = self.values(data, row)
        if row:
            remote = guard(self.c, self.content.one(TEMPLATE, rid, list(set(IDENTITY + list(vals)))),
                           row['create_date'])
            delta = changed(vals, remote, TEMPLATE)
            if {'uom_id','uom_po_id','type'} & set(delta):
                raise Issue('Diferencia en tipo o unidades de medida. Revise la plantilla antes de actualizar.')
        else:
            delta = vals
            if len(self.codes) == 1:
                delta['default_code'] = self.codes[0]
        commands, options, extra = self.attributes(data['attributes'], rid)
        if commands:
            delta['attribute_line_ids'] = commands
        if delta:
            self.notes.append(', '.join(sorted(delta)))
        if not row:
            rid = self.create(TEMPLATE, delta)
            if not self.preview:
                try:
                    created = guard(self.c, self.c.one(TEMPLATE, rid, IDENTITY))
                    stamp = created['create_date']
                except Exception as exc:
                    raise Issue(f'Verificación tras el alta · product.template. El destino devolvió el ID {rid}. '
                                + error_text(exc)) from None
        else:
            stamp = row['create_date']
            self.write(TEMPLATE, rid, delta)
        if not self.preview and not link:
            try:
                if previous:
                    previous.write(dict(remote_id=rid, stamp=stamp, codes=[], children={}))
                    link = previous
                    self.notes.append(f'Nuevo vínculo con plantilla ID {rid}')
                else:
                    link = self.links.create(dict(target_id=self.t.id, source_id=pid, remote_id=rid, stamp=stamp))
            except Exception as exc:
                raise Issue(f'Vinculación local · opos.link. La plantilla remota ID {rid} ya existe. '
                            + error_text(exc)) from None
        try:
            if optima and not row and not self.preview:
                link.children = dict(link.children or {}, optima=optima)
            variants = self.variants(data, rid, options, extra, bool(commands))
            if not self.preview and link.codes != self.codes:
                link.codes = self.codes
            for model, key in [(SELLER, 'vendors'), (IMAGE, 'gallery')]:
                try:
                    self.children(model, data[key], rid, variants, link)
                except Exception as exc:
                    self.warnings.append(model + ': ' + error_text(exc))
                if model == SELLER and self.seed_optima and optima and optima['pending']:
                    try:
                        self.finish_optima(data, rid, variants, link, optima)
                    except Exception as exc:
                        self.warnings.append('Tarifa de Óptima · ' + error_text(exc))
        except Exception as exc:
            self.warnings.append('Variantes: ' + error_text(exc))
        if self.warnings:
            if not self.preview and not row:
                self.warnings.insert(0, f'Plantilla creada en destino (ID {rid}). Revise los pasos pendientes.')
            return 'error', ' / '.join(self.warnings + self.notes)
        modified = any(not x.startswith('Vinculación a') for x in self.notes)
        result = 'create' if not row else ('update' if modified else 'same')
        return result, ' / '.join(self.notes)
