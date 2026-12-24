"""Portable XML-RPC adapter and reconciliation rules. No imports from Odoo."""
from copy import copy
import hashlib
import math
from datetime import date, datetime
import re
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
        self.companies = {x['partner_id'][0] for x in self.find(
            'res.company', [], ['partner_id'], 0) if x['partner_id']}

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
            self.cache[model] = self.call(model, 'fields_get', [], attributes=['type', 'readonly'])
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


PARTNER = 'res.partner'
BANK = 'res.partner.bank'
IDENTITY = ['name', 'ref', 'vat', 'email', 'parent_id', 'type', 'is_company',
            'active', 'company_id', 'user_ids', 'create_date']


def rel(value):
    return value[0] if isinstance(value, (list, tuple)) and value else value or False


def norm(value):
    return ' '.join((value or '').casefold().split())


def number(value):
    return re.sub('[^0-9A-Z]', '', (value or '').upper())


def fingerprint(value):
    # Store only a comparison digest in the local mapping.
    return hashlib.sha256(number(value).encode('ascii')).hexdigest()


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
        raise Issue('Coincidencia múltiple por %s. Revise la vinculación.' % label)
    return rows[0] if rows else None


def guard(client, row, stamp=None):
    if not row:
        raise Issue('No se encuentra la ficha vinculada. Revise ID y permisos en destino.')
    if not row.get('create_date') or (stamp and stamp != row['create_date']):
        raise Issue('La identidad del registro remoto ha cambiado. Revise la vinculación.')
    if row['id'] in client.companies or row['user_ids'] or row['type'] == 'private':
        raise Issue('Ficha protegida de compañía o usuario en destino.')
    if rel(row['company_id']) not in (False, client.company):
        raise Issue('El contacto pertenece a otra compañía en destino.')
    return row


def match(client, source_id, marker, vals, legacy):
    """Never use a weak match for a deletion. Remote ids are not local ids."""
    def lookup(domain, label):
        row = unique(client.find(PARTNER, domain, IDENTITY), label)
        return guard(client, row) if row else None

    row = lookup([('ref', '=', marker)], 'referencia de sincronización')
    if row:
        return row
    if legacy:
        row = lookup([('ref', '=', 'ORIGEN_%d' % source_id)], 'referencia antigua')
        if row:
            return row
    parent = vals.get('parent_id') or False
    scope = [('parent_id', '=', parent), ('type', '=', vals['type'])]
    vat, email = vals.get('vat'), vals.get('email')
    # A child may inherit its parent's tax number. Always stay under that parent.
    row = choose_partner(client, scope, vals.get('name'), vat, IDENTITY,
                         'Contacto de origen ID %s' % source_id, 'Revise Vincular ficha.',
                         use_vat=not parent)
    if email:
        mail_domain = scope + [('email', '=ilike', literal_pattern(email))]
        emails = client.find(PARTNER, mail_domain, IDENTITY)
        if row and emails:
            if not any(r['id'] == row['id'] for r in emails) and not client.find(
                    PARTNER, mail_domain + [('id', '=', row['id'])], ['id'], 1):
                raise Issue('El correo y el nombre o NIF apuntan a contactos distintos.')
        elif not row and emails:
            candidate = unique(emails, 'correo')
            if not vals.get('name') or norm(candidate['name']) != norm(vals['name']):
                raise Issue('El correo coincide con otra ficha. Vincule manualmente.')
            row = candidate
    if row:
        guard(client, row)
        if (row['is_company'] != vals['is_company']
                or (row['ref'] or '').startswith(('SYNC_', 'ORIGEN_'))
                or (row['vat'] and vat and number(row['vat']) != number(vat))):
            raise Issue('Identidad dudosa por nombre, NIF o correo. Vincule manualmente.')
    return row


def confirm_deleted_contact(client, rid):
    # A search can hide an existing row due to record rules. Read a stored
    # field by ID, including archived contacts. Fail closed on any other result.
    try:
        records = client.call(PARTNER, 'read', [[rid], ['create_date']])
    except Exception as exc:
        raise Issue(f'No se pudo comprobar el contacto remoto ID {rid}. ' + error_text(exc)) from None
    if records != []:
        raise Issue(f'Lecturas contradictorias para el contacto remoto ID {rid}. '
                    'Revise la compañía y los permisos del usuario técnico.')


def diff(vals, remote):
    changes = {}
    for key, value in vals.items():
        try:
            if rel(remote[key]) != (value or False):
                changes[key] = value
        except Exception as exc:
            raise Issue(f'Comparación · {PARTNER} · Campo {_field(key)}. {error_text(exc)}') from None
    return changes


def push(client, model, values, preview, rid=None):
    """Use one validation path for both simulations and live partner/bank writes."""
    operation = 'Actualización' if rid else 'Alta'
    values = prepare_values(operation, model, values, preview)
    if preview:
        return rid
    try:
        if rid:
            if values:
                client.write(model, rid, values)
            return rid
        return client.create(model, values)
    except Exception as exc:
        raise operation_error(exc, operation, model, values, rid) from None


def remove(client, rid, stamp, preview=False):
    if not stamp:
        raise Issue('Baja sin identidad verificada.')
    row = guard(client, client.one(PARTNER, rid, IDENTITY + ['child_ids']), stamp)
    if row['child_ids']:
        if not preview and row['active']:
            push(client, PARTNER, {'active': False}, False, rid)
        return 'archive', 'Con dependientes. Se evita el borrado en cascada.'
    if preview:
        return 'delete', 'Se intentaría eliminar y, si Odoo lo impide, archivar.'
    try:
        if client.call(PARTNER, 'unlink', [[rid]]):
            return 'delete', ''
    except rpc.Fault:
        # A transport error has an unknown outcome and must never trigger another write.
        pass
    if row['active']:
        push(client, PARTNER, {'active': False}, False, rid)
    return 'archive', 'El destino impidió eliminar. Contacto archivado.'


def reconcile_banks(client, rid, accounts, previous, preview=False):
    """Only touch owned numbers. Never transfer payment trust or overwrite an IBAN."""
    available = client.fields(BANK)
    keys = ['acc_number', 'create_date'] + [k for k in ('active', 'allow_out_payment') if k in available]
    rows = client.find(BANK, [('partner_id', '=', rid)], keys, 0) if rid else []
    by_id = {r['id']: r for r in rows}
    wanted = {fingerprint(x): x for x in accounts}
    if fingerprint('') in wanted or len(wanted) != len(accounts):
        raise Issue('Cuenta vacía o duplicada en origen.')
    result, changes = {}, []
    retire = []
    for key, old in previous.items():
        row = by_id.get(old['id'])
        if not row or not old['stamp'] or row['create_date'] != old['stamp'] or fingerprint(row['acc_number']) != key:
            raise Issue('Cuenta vinculada ausente o alterada en destino. Revise en ambos Odoos.')
        if key not in wanted and row.get('active', True):
            if row.get('allow_out_payment', True) or 'active' not in available:
                raise Issue('Baja bancaria protegida. Requiere revisión en destino.')
            retire.append(row)
    for key, value in wanted.items():
        row = unique([r for r in rows if fingerprint(r['acc_number']) == key], 'cuenta')
        if row and not row.get('active', True):
            if row.get('allow_out_payment', True):
                raise Issue('Cuenta validada archivada. Requiere revisión en destino.')
            push(client, BANK, {'active': True}, preview, row['id'])
            changes.append('reactivación bancaria')
        if not row:
            changes.append('alta bancaria')
            bank_id = push(client, BANK, {'partner_id': rid, 'acc_number': value}, preview)
            if preview:
                continue
            row = client.one(BANK, bank_id, keys)
            if not row:
                raise Issue('No se pudo verificar el alta bancaria.')
        result[key] = {'id': row['id'], 'stamp': row['create_date']}
    for row in retire:
        push(client, BANK, {'active': False}, preview, row['id'])
        changes.append('baja bancaria')
    return result, changes
