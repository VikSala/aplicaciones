"""One adapter for the active database and configured Odoo servers."""
from .commercial import P, T, I, chunks, stock_index
from .rpc import Issue


class Backend:
    def __init__(self, *, client=None, env=None, company=None, legacy=False):
        self.client, self.env = client, env
        self.company = client.company if client else company
        self.legacy = legacy
        self.context = dict(active_test=legacy, lang='es_ES', bin_size=True,
                            tracking_disable=True, mail_create_nosubscribe=True,
                            allowed_company_ids=[self.company], force_company=self.company)
        self.meta = {}
        if client:
            client.ctx.update(self.context)

    def scope(self):
        return [('company_id', 'in', [False, self.company])]

    def model(self, name):
        return self.env[name].with_context(self.context)

    def fields(self, model):
        if model not in self.meta:
            self.meta[model] = (self.client.call(model, 'fields_get', [], attributes=['type'])
                                if self.client else self.model(model).fields_get(attributes=['type']))
        return self.meta[model]

    def require(self, model, names):
        missing = sorted(set(names) - set(self.fields(model)))
        if missing:
            raise Issue(f'{model}. Campos ausentes o inaccesibles: ' + ', '.join(missing))

    def find(self, model, domain, fields):
        result = []
        last = 0
        while True:
            args = list(domain) + [('id', '>', last)]
            opts = dict(fields=fields, limit=1000, order='id')
            rows = (self.client.call(model, 'search_read', [args], **opts) if self.client else
                    self.model(model).search_read(args, **opts))
            if self.legacy and not isinstance(rows, list):
                raise Issue('Odoo 16 devolvió una respuesta de stock no válida.')
            if not rows:
                break
            result.extend(rows)
            if rows[-1]['id'] <= last:
                raise Issue(f'{model}. La paginación del destino es incorrecta.')
            last = rows[-1]['id']
        return result

    def stock(self, name, codes=None):
        fields = ['default_code', 'qty_available']
        domain = self.scope()
        if self.legacy:
            # Only Odoo 16 contributes positive, active stock. Filter before
            # matching SKU duplicates, including when a template is archived.
            fields.append('active')
            domain.extend([('active', '=', True), ('product_tmpl_id.active', '=', True),
                           ('qty_available', '>', 0)])
        self.require(P, fields)
        batches = [None] if codes is None else chunks(list(codes), 800)
        rows = []
        for batch in batches:
            term = ('default_code', '!=', False) if batch is None else ('default_code', 'in', batch)
            rows.extend(self.find(P, domain + [term], fields))
        return stock_index(rows, name, available_only=self.legacy)

    def write(self, model, ids, values):
        if model not in (T, P, I) or 'qty_available' in values or 'categ_id' in values:
            raise Issue('Operación comercial no permitida.')
        if self.client:
            ok = self.client.call(model, 'write', [ids, values])
        else:
            recs = self.model(model).browse(ids)
            if len(recs.exists()) != len(ids):
                raise Issue(f'{model}. Hay registros eliminados desde la preparación.')
            ok = recs.write(values)
        if not ok:
            raise Issue(f'{model}. Escritura no confirmada.')

    def create_images(self, data):
        if self.client:
            ids = self.client.call(I, 'create', [data])
        else:
            ids = self.model(I).create(data).ids
        if not isinstance(ids, list) or len(ids) != len(data):
            raise Issue('No se pudo confirmar la creación de las imágenes.')
