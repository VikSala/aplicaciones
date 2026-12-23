"""HTTP(S) transport and authenticated Odoo XML-RPC access."""
import re
import ssl
import http.client
from ipaddress import ip_address
import xmlrpc.client as rpc
from urllib.parse import urlsplit


class Issue(Exception):
    """Only locally defined messages without credentials or customer values."""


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
        self.ctx.update(allowed_company_ids=[self.company], force_company=self.company)

    def call(self, model, method, args, **kwargs):
        try:
            return self.api.execute_kw(self.db, self.uid, self.password, model, method, args,
                                       dict(kwargs, context=self.ctx))
        except Exception as exc:
            fields = kwargs.get('fields') or []
            if method == 'write':
                fields = sorted(args[1])
            raise Issue(f'{model}.{method} {", ".join(fields)}. ' + reason(exc)) from None

    def one(self, model, rid, fields):
        rows = self.call(model, 'search_read', [[('id', '=', rid)]], fields=fields, limit=1)
        return rows[0] if rows else None


def reason(exc):
    if isinstance(exc, Issue):
        return str(exc)
    if isinstance(exc, rpc.Fault):
        kinds = re.findall(r'\b(AccessDenied|AccessError|ValidationError|UserError|MissingError|TypeError|ValueError)\b', exc.faultString or '')
        error = kinds[-1] if kinds else 'Error XML-RPC'
        return error + ' en destino. Revise permisos, compañía y campos instalados.'
    if isinstance(exc, (OSError, rpc.Error)):
        return 'Fallo de conexión. Revise la URL, el puerto y el certificado.'
    return 'Error de Odoo (' + type(exc).__name__ + ').'
