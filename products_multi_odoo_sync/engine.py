"""Portable XML-RPC adapter and reconciliation rules. No imports from Odoo."""
from copy import copy
from functools import cached_property
from datetime import date, datetime
import re
import math
import ssl
import http.client
from ipaddress import ip_address
import xmlrpc.client as rpc
from urllib.parse import urlsplit


class Issue(Exception):
    """Only locally defined messages without credentials or customer values."""


NAME_LANG = 'es_ES'


def name_client(client, env):
    # Set the lookup language once per connection, before matching or writing.
    active = [('active', '=', True), ('code', '=', NAME_LANG)]
    if not env['res.lang'].search(active, limit=1):
        raise Issue('Active el español (es_ES) en origen.')
    if not client.find('res.lang', active, ['code'], limit=1):
        raise Issue('Active el español (es_ES) en destino.')
    return client.with_language(NAME_LANG)


def endpoint(url):
    """Validate a base URL without resolving or connecting to the host."""
    try:
        raw = url.strip()
        parts = urlsplit(raw)
        host = parts.hostname
        if (parts.scheme not in ('http', 'https') or not host or parts.username is not None
                or '?' in raw or '#' in raw or parts.path.rstrip('/') or parts.port == 0
                or parts.netloc.endswith(':') or any(ord(c) < 32 for c in url)
                or any(c.isspace() or c == chr(92) for c in raw)):
            raise ValueError
        if ':' in host or re.fullmatch(r'[0-9.]+', host):
            address = ip_address(host)
            if address.is_unspecified or address.is_multicast or '%' in host:
                raise ValueError
            authority = f'[{host}]' if address.version == 6 else host
        else:
            authority = host.encode('idna').decode('ascii').lower()
            if len(authority) > 254 or not all(
                    re.fullmatch(r'[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?', part)
                    for part in authority.removesuffix('.').split('.')):
                raise ValueError
        if parts.port is not None:
            authority += f':{parts.port}'
        if parts.netloc.isascii() and parts.netloc.lower() != authority:
            raise ValueError
    except (ValueError, AttributeError):
        raise Issue('Use una URL base HTTP o HTTPS con dominio o IP y puerto opcional, '
                    'sin rutas ni credenciales.') from None
    return parts.scheme + '://' + authority


class Transport(rpc.SafeTransport):
    def __init__(self):
        super().__init__(context=ssl.create_default_context())

    def make_connection(self, host):
        conn = super().make_connection(host)
        conn.timeout = 12
        return conn

    def request(self, *args, **kwargs):
        # Do not let xmlrpc.client transparently replay a create after a disconnect.
        return self.single_request(*args, **kwargs)


class HttpTransport(rpc.Transport):
    """Use HTTP only for explicitly configured HTTP destinations. Never replay requests."""
    def make_connection(self, host):
        if self._connection and host == self._connection[0]:
            return self._connection[1]
        parts = urlsplit('http://' + host)
        conn = http.client.HTTPConnection(host, timeout=12)
        if parts.hostname == 'localhost':
            # Preserve the Host header for dbfilter, but only dial loopback.
            dial = conn._create_connection
            conn._create_connection = lambda address, *a, **kw: dial(('127.0.0.1', address[1]), *a, **kw)
        self._connection = (host, conn)
        return conn

    def request(self, *args, **kwargs):
        return self.single_request(*args, **kwargs)


class Client:
    def __init__(self, url, db, login, password, company):
        url = endpoint(url)
        transport = HttpTransport if url.startswith('http://') else Transport
        common = rpc.ServerProxy(url + '/xmlrpc/2/common', transport=transport())
        if not password:
            raise Issue('Falta la contraseña del usuario técnico en Ajustes.')
        with common:
            self.uid = common.authenticate(db, login, password, {})
        if not self.uid:
            raise Issue('Odoo ha rechazado el acceso. Revise la base de datos, el usuario técnico y su contraseña.')
        self.db, self.password = db, password
        self.api = rpc.ServerProxy(url + '/xmlrpc/2/object', transport=transport())
        self.ctx = dict(active_test=False, tracking_disable=True, mail_create_nosubscribe=True,
                        mail_create_nolog=True, mail_notrack=True, mail_notify_force_send=False)
        self.cache = {}
        user = self.one('res.users', self.uid, ['company_id', 'company_ids'])
        if not user or (company and company not in user['company_ids']):
            raise Issue('La compañía de destino no está autorizada para el usuario técnico.')
        self.company = company or user['company_id'][0]
        self.ctx['allowed_company_ids'] = [self.company]

    @cached_property
    def currency(self):
        # Resolve the code after the language check on the catalogue connection.
        client = self if self.ctx.get('lang') == NAME_LANG else self.with_language(NAME_LANG)
        currency = client.one('res.company', self.company, ['currency_id'])['currency_id'][0]
        return client.one('res.currency', currency, ['name'])['name']

    def with_language(self, code):
        """Share authentication, never change the language for unrelated requests."""
        scoped = copy(self)
        scoped.ctx = dict(self.ctx, lang=code)
        scoped.cache = {}
        return scoped

    def call(self, model, method, args, **kwargs):
        try:
            return self.api.execute_kw(self.db, self.uid, self.password, model, method, args,
                                       dict(kwargs, context=self.ctx))
        except Exception as exc:
            # The caller handles write context and the special unlink/archive fallback.
            if method in ('fields_get', 'search_read'):
                op = 'Consultar campos' if method == 'fields_get' else 'Lectura'
                raise operation_error(exc, op, model, kwargs.get('fields', ())) from None
            raise

    def fields(self, model):
        if model not in self.cache:
            self.cache[model] = self.call(model, 'fields_get', [], attributes=['type', 'readonly', 'relation', 'required'])
        return self.cache[model]

    def find(self, model, domain, fields, limit=2):
        try:
            domain = _wire(domain, 'dominio')
        except Issue as exc:
            raise Issue(f'Búsqueda · {model} · {exc}') from None
        return self.call(model, 'search_read', [domain], fields=fields, limit=limit)

    def one(self, model, rid, fields):
        rows = self.find(model, [('id', '=', rid)], fields, 1)
        return rows[0] if rows else None

    def write(self, model, rid, vals):
        if vals and not self.call(model, 'write', [[rid], vals]):
            raise Issue('El destino rechazó la modificación en ' + model + '.')

    def create(self, model, vals):
        rid = self.call(model, 'create', [vals])
        if type(rid) is not int or rid <= 0:
            raise Issue('El destino no confirmó el alta en ' + model + '.')
        return rid


# Keep credentials, business values, tracebacks and remote fault bodies out of the history.
_FIELD = re.compile(r'[A-Za-z_][A-Za-z0-9_]{0,100}')
_BAD_XML = re.compile('[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]')
_KINDS = ('AccessDenied', 'AccessError', 'ValidationError', 'UserError', 'MissingError',
          'IntegrityError', 'NotNullViolation', 'UniqueViolation', 'ForeignKeyViolation',
          'TypeError', 'ValueError', 'KeyError', 'AttributeError', 'OverflowError', 'UnicodeEncodeError')


def _field(key):
    return str(key) if isinstance(key, str) and _FIELD.fullmatch(key) else 'campo sin identificar'


def _wire(value, path):
    """Produce XML-RPC primitives without flattening relations or encoding HTML twice."""
    if isinstance(value, str):
        # The stdlib XML-RPC marshaller rejects subclasses such as markupsafe.Markup.
        text = str.__str__(value)
        if _BAD_XML.search(text):
            raise Issue(f'Campo {path}. Texto con caracteres no válidos para XML. Revise el contenido.')
        return text
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        if not rpc.MININT <= value <= rpc.MAXINT:
            raise Issue(f'Campo {path}. OverflowError. Entero fuera del intervalo XML-RPC de 32 bits.')
        return int(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise Issue(f'Campo {path}. El número debe ser finito.')
        return float(value)
    if isinstance(value, datetime):
        return value.strftime('%Y-%m-%d %H:%M:%S')
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, (list, tuple)):
        return [_wire(v, f'{path}[{i}]') for i, v in enumerate(value)]
    if isinstance(value, dict):
        if any(not isinstance(k, str) for k in value):
            raise Issue(f'Campo {path}. TypeError. XML-RPC requiere claves de texto.')
        return {str(k): _wire(v, f'{path}.{_field(k)}') for k, v in value.items()}
    if isinstance(value, (bytes, bytearray)):
        return bytes(value)
    if isinstance(value, rpc.Binary):
        return value
    raise Issue(f'Campo {path}. TypeError. Tipo {_field(type(value).__name__)} no admitido por XML-RPC.')


def prepare_values(operation, model, values, preview=False):
    """Validate writes locally. Simulations also exercise the real XML-RPC encoder."""
    result = {}
    for key, raw in values.items():
        field = _field(key)
        try:
            result[key] = _wire(raw, field)
            if preview:
                rpc.dumps(({key: result[key]},), allow_none=False)
        except Issue as exc:
            raise Issue(f'{operation} · {model} · {exc}') from None
        except Exception as exc:
            raise Issue(f'{operation} · {model} · Campo {field}. Preparación XML-RPC. '
                        f'{error_text(exc)}') from None
    return result


def _remote_reason(fault):
    text = fault.faultString or ''
    # Prefer the last exception in a chained traceback.
    kinds = re.findall(r'\b(' + '|'.join(_KINDS) + r')\b', text)
    kind = kinds[-1] if kinds else 'Error XML-RPC'
    if kind in ('AccessError', 'AccessDenied'):
        hint = 'Revise los permisos del usuario técnico y la compañía.'
    elif 'Invalid field' in text or 'Unknown field' in text:
        hint = 'El destino no reconoce el campo. Compruebe los módulos instalados.'
    elif 'Wrong value for' in text:
        hint = 'El destino rechazó el valor. Revise el tipo y las opciones admitidas.'
    elif kind == 'NotNullViolation' or 'mandatory field' in text.lower():
        hint = 'Falta un dato obligatorio en destino.'
    elif kind == 'UniqueViolation':
        hint = 'Ya existe un registro con esa combinación de datos.'
    elif kind == 'TypeError':
        hint = 'Revise los tipos de datos y las automatizaciones del destino.'
    else:
        hint = 'Consulte el registro de Odoo de destino para esta ejecución.'
    return f'{kind} en destino. {hint}'


def _fault_fields(exc, model, fields):
    if not isinstance(exc, rpc.Fault):
        return []
    text = exc.faultString or ''
    # Explicit field references can name a required column missing from the request.
    # Accept only technical identifiers in structured messages, never raw values.
    explicit = (
        r'(?:Wrong value for|Invalid value for|Valor erróneo para)\s+' + re.escape(model) + r'\.([a-z_]\w*)\b',
        r'(?:Field|Campo):[^\n()]{0,90}\(([a-z_]\w*)\)',
        r'(?:null value in column|valor nulo en la columna)\s+["\x27]([a-z_]\w*)["\x27]',
    )
    direct = {n for pat in explicit for n in re.findall(pat, text, re.I)
              if _FIELD.fullmatch(n) and n not in ('password', 'secret', 'api_key')}
    if direct:
        return sorted(direct)[:5]
    patterns = (
        r'(?:Invalid field|Unknown field|column|columna|Field|Campo)\s*[:=]?\s*["\x27`]?([a-zA-Z_]\w*)\b',
        r'(?:KeyError|AttributeError):\s*["\x27]([a-zA-Z_]\w*)["\x27]',
    )
    found = {name for p in patterns for name in re.findall(p, text, re.I)}
    return sorted(found.intersection(fields))


def operation_error(exc, operation, model, fields=(), rid=None):
    names = sorted({_field(k) for k in fields})
    matches = _fault_fields(exc, model, names)
    ident = f' (ID {rid})' if type(rid) is int and rid > 0 else ''
    header = f'{operation} · {model}{ident}'
    if matches:
        header += ' · Campo indicado por Odoo: ' + ', '.join(matches)
    elif len(names) == 1:
        header += ' · Campo de la operación: ' + names[0]
    elif names:
        header += ' · Campo sin identificar'
    detail = header + '. ' + error_text(exc)
    if names and not matches and len(names) > 1:
        detail += ' Campos de la operación: ' + ', '.join(names) + '.'
    return Issue(detail)


def _type_hint(exc):
    if not isinstance(exc, TypeError):
        return ''
    text = str(exc)
    if 'cannot marshal None' in text:
        return ' XML-RPC recibió un valor nulo.'
    if 'cannot marshal' in text:
        return ' XML-RPC no admite el tipo de dato enviado.'
    if 'unhashable type' in text:
        return ' Se utilizó un dato no válido como clave.'
    if 'not subscriptable' in text:
        return ' Se intentó acceder por índice a un dato incompatible.'
    if 'not iterable' in text:
        return ' Se esperaba una lista de elementos.'
    return ''


def _local_site(exc):
    tb, site = exc.__traceback__, ''
    while tb:
        code = tb.tb_frame.f_code
        if tb.tb_frame.f_globals.get('__name__', '').split('.')[-1] in (
                'catalog', 'transfer', 'runs', 'engine', 'settings'):
            site = f' {code.co_filename.rsplit("/", 1)[-1]}, {code.co_name}, línea {tb.tb_lineno}.'
        tb = tb.tb_next
    return site


def error_text(exc):
    if isinstance(exc, Issue):
        return str(exc)
    if isinstance(exc, rpc.Fault):
        return _remote_reason(exc)
    if isinstance(exc, (OSError, rpc.ProtocolError, rpc.ResponseError)):
        return 'Error de conexión. Revise la URL, el puerto, la disponibilidad y el certificado si usa HTTPS.'
    reason = {
        TypeError: 'Tipo de dato u operación incompatible',
        ValueError: 'Valor o formato no admitido',
        KeyError: 'Falta una clave en los datos recibidos',
        AttributeError: 'Atributo no disponible',
        OverflowError: 'Valor fuera del intervalo admitido',
        UnicodeDecodeError: 'No se pudo decodificar el contenido',
    }.get(type(exc), 'Fallo local')
    return f'{reason} ({type(exc).__name__}).' + _type_hint(exc) + _local_site(exc)


TEMPLATE = 'product.template'
VARIANT = 'product.product'
SELLER = 'product.supplierinfo'
IMAGE = 'product.image'
LINE = 'product.template.attribute.line'
PTAV = 'product.template.attribute.value'
IDENTITY = ['name', 'company_id', 'create_date', 'active']


def rel(value):
    return value[0] if isinstance(value, (list, tuple)) and value else value or False


def literal_pattern(value):
    """Treat user-entered names as complete strings, including SQL wildcards."""
    return ''.join((chr(92) if c in ('%', '_', chr(92)) else '') + c for c in value)


def choose_partner(client, scope, name, vat, fields, label, advice, use_vat=True):
    """Prefer one common match, then an unambiguous single criterion. Never pick the first."""
    name = (name or '').strip()
    vat = (vat or '').strip()
    by_name = [('name', '=ilike', literal_pattern(name))] if name else []
    by_vat = [('vat', '=', vat)] if vat and use_vat else []

    def search(terms):
        return client.find('res.partner', scope + terms, fields, 11) if terms else []

    def conflict(reason, rows):
        ids = sorted({r['id'] for r in rows})
        candidates = ', '.join(map(str, ids[:10])) + (', …' if len(ids) > 10 else '')
        raise Issue('%s. %s (ID de destino %s). %s' % (label, reason, candidates, advice))

    names = search(by_name)
    vats = search(by_vat)
    if names and vats:
        # A combined remote query avoids missing a match beyond the first page.
        if len(names) == 1 and len(vats) == 1 and names[0]['id'] == vats[0]['id']:
            return names[0]
        both = search(by_name + by_vat)
        if len(both) == 1:
            return both[0]
        if both:
            conflict('Varios contactos con el mismo nombre y NIF', both)
        conflict('El nombre y el NIF apuntan a fichas distintas', names + vats)
    if len(vats) > 1:
        conflict('NIF repetido sin coincidencia única por nombre', vats)
    if len(names) > 1:
        conflict('Nombre repetido sin coincidencia única por NIF', names)
    if vats:
        return vats[0]
    if names:
        remote_vat = names[0].get('vat')
        if remote_vat and vat and remote_vat.strip().casefold() != vat.casefold():
            conflict('Mismo nombre con NIF distinto', names)
        return names[0]
    return None


def unique(rows, label):
    if len(rows) > 1:
        raise Issue('Varias coincidencias para %s. Revise las equivalencias.' % label)
    return rows[0] if rows else None


def guard(client, row, stamp=None):
    if not row:
        raise Issue('No se encuentra la plantilla remota. Revise el vínculo y los permisos de lectura.')
    if not row.get('create_date'):
        raise Issue('No se pudo leer la fecha de creación de la plantilla remota. Revise los permisos.')
    if stamp and stamp != row['create_date']:
        raise Issue(f"Plantilla remota ID {row['id']}. La fecha de creación difiere del vínculo. "
                    'Revise la identidad de la ficha antes de vincularla.')
    if rel(row['company_id']) not in (False, client.company):
        raise Issue('Producto de otra compañía en destino.')
    return row


def changed(values, row, model="registro"):
    changes = {}
    for key, value in values.items():
        try:
            current = row[key]
            if isinstance(value, list):
                same = set(current or []) == set(value[0][2])
            elif isinstance(value, float):
                same = math.isclose(value, current or 0.0, rel_tol=0.0, abs_tol=0.0000001)
            elif isinstance(current, rpc.Binary):
                same = current.data == value.encode('ascii') if value else False
            else:
                same = rel(current) == (value or False)
            if not same:
                changes[key] = value
        except Exception as exc:
            raise Issue(f'Comparación · {model} · Campo {_field(key)}. {error_text(exc)}') from None
    return changes


def check_skus(variants):
    codes = [v.get('default_code') or '' for v in variants]
    if not codes or any(not c.strip() or c.strip() != c for c in codes):
        raise Issue('Falta referencia interna o contiene espacios extremos. Revise las variantes.')
    if len(codes) != len(set(codes)):
        raise Issue('Hay referencias repetidas en origen.')
    return sorted(codes)


def _confirm_missing(client, link, codes, allow_recreate):
    rid = link.remote_id
    # search_read alone cannot distinguish deletion from record rules. Read a
    # stored field by ID, including archived records. Only [] confirms absence.
    try:
        records = client.call(TEMPLATE, 'read', [[rid], ['create_date']])
    except Exception as exc:
        raise Issue(f'No se pudo comprobar la plantilla remota ID {rid}. '
                    'Revise el acceso del usuario técnico. ' + error_text(exc)) from None
    if records != []:
        raise Issue(f'Lecturas contradictorias para la plantilla remota ID {rid}. '
                    'Revise el vínculo y los permisos antes de repetir el envío.')
    if not allow_recreate:
        raise Issue(f'La plantilla remota ID {rid} ya no existe. Si desea volver a crearla, '
                    'use «Solo el producto abierto» para este destino.')
    if not link.codes or sorted(link.codes) != codes:
        raise Issue(f'La plantilla remota ID {rid} ya no existe y las referencias actuales '
                    'no coinciden con las verificadas en el vínculo. Revise el producto.')
    if client.find(VARIANT, [('product_tmpl_id', '=', rid)], ['id'], 1):
        raise Issue(f'Aún hay variantes de la plantilla remota ID {rid}. Revise el vínculo.')


def locate(client, codes, link, name, *, allow_recreate=False):
    hits = client.find(VARIANT, [('default_code', 'in', codes)], ['product_tmpl_id', 'default_code'], 0)
    if len({r['default_code'] for r in hits}) != len(hits):
        raise Issue('Referencia interna duplicada en destino.')
    tids = {rel(r['product_tmpl_id']) for r in hits}
    if len(tids) > 1:
        raise Issue('Las referencias apuntan a plantillas distintas. Revise los SKU.')
    if link:
        if tids and link.remote_id not in tids:
            raise Issue(f'La referencia corresponde a la plantilla remota ID {next(iter(tids))} '
                        f'y el vínculo apunta al ID {link.remote_id}. Revise ambas fichas antes de vincular.')
        row = client.one(TEMPLATE, link.remote_id, IDENTITY)
        if row is not None:
            return guard(client, row, link.stamp)
        if tids:
            raise Issue(f'La plantilla remota ID {link.remote_id} tiene referencias en destino '
                        'pero no se puede leer. Revise la compañía y los permisos.')
        _confirm_missing(client, link, codes, allow_recreate)
    if tids:
        tid = tids.pop()
        siblings = client.find(VARIANT, [('product_tmpl_id', '=', tid)], ['default_code'], 0)
        if any((v['default_code'] or '') not in codes for v in siblings):
            raise Issue('Coincidencia parcial de SKU. Revise las variantes y vincule manualmente.')
        return guard(client, client.one(TEMPLATE, tid, IDENTITY))
    # A previous multi-variant creation may have committed before assigning the SKUs.
    names = client.find(TEMPLATE, [('name', '=', name)], ['id'], 0)
    if names and client.find(VARIANT, [('product_tmpl_id', 'in', [r['id'] for r in names]),
                                       ('default_code', '=', False)], ['id'], 1):
        raise Issue('Hay una plantilla del mismo nombre con referencias vacías. Revise y vincule.')
    return None


def remove(client, link, preview):
    if not link:
        return 'skip', 'Baja sin vínculo. No se toca el destino.'
    row = guard(client, client.one(TEMPLATE, link.remote_id, IDENTITY), link.stamp)
    variants = client.find(VARIANT, [('product_tmpl_id', '=', link.remote_id)], ['default_code'], 0)
    if not link.codes or check_skus(variants) != sorted(link.codes):
        raise Issue('Las referencias remotas cambiaron. Baja bloqueada hasta verificar la ficha.')
    if preview:
        return 'delete', 'Se intentaría eliminar y, si Odoo lo impide, archivar.'
    try:
        if client.call(TEMPLATE, 'unlink', [[row['id']]]):
            return 'delete', ''
    except rpc.Fault:
        pass
    if row['active']:
        client.write(TEMPLATE, row['id'], {'active': False})
    return 'archive', 'El destino impidió eliminar. Producto archivado.'


def set_ids(ids):
    return [[6, 0, sorted(set(ids))]]


def price_for(mode, new, amount):
    if mode == 'source' or (mode == 'zero_new' and not new):
        return amount
    return 0.0 if new else None
