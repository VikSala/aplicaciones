"""XML-RPC constrained to read-only models/methods, host allowlist and timeouts."""
import ipaddress
import re
import socket
import urllib.parse
import xmlrpc.client
from app.config import settings

ALLOWED_MODELS = frozenset({
    "res.users", "res.company", "res.currency", "hr.employee", "sale.order", "sale.order.line",
    "project.project", "project.task", "account.analytic.account", "account.analytic.line",
    "purchase.order", "purchase.order.line", "account.move", "account.move.line",
    "product.product", "product.template", "product.category"
})
ALLOWED_METHODS = frozenset({"fields_get", "search", "read", "search_read", "search_count"})


class OdooError(Exception):
    pass


class TimeoutTransport(xmlrpc.client.Transport):
    def __init__(self, *, timeout: int, **kwargs):
        super().__init__(**kwargs)
        self.timeout = timeout

    def make_connection(self, host):
        connection = super().make_connection(host)
        connection.timeout = self.timeout
        return connection


class TimeoutSafeTransport(xmlrpc.client.SafeTransport):
    def __init__(self, *, timeout: int, **kwargs):
        super().__init__(**kwargs)
        self.timeout = timeout

    def make_connection(self, host):
        connection = super().make_connection(host)
        connection.timeout = self.timeout
        return connection


def validate_odoo_url(url: str) -> str:
    u = urllib.parse.urlsplit(url)
    if u.scheme not in ("http", "https") or not u.hostname or u.username or u.password or u.query or u.fragment or (u.path not in ("", "/")):
        raise ValueError("URL inválida: solo esquema, host y puerto")
    if u.hostname.lower() not in settings.host_allowlist:
        raise ValueError("Host no autorizado. Configura ALLOWED_ODOO_HOSTS en el servidor.")
    if u.scheme == "http" and not settings.allow_insecure_odoo_http:
        raise ValueError("HTTP bloqueado. Configura HTTPS o túnel seguro.")
    if u.port and not (1 <= u.port <= 65535):
        raise ValueError("Puerto inválido")
    return f"{u.scheme}://{u.netloc}".rstrip("/")


class OdooReader:
    def __init__(self, url: str, database: str, login: str, password: str):
        self.url = validate_odoo_url(url)
        self.database, self.login, self.password = database, login, password
        secure = self.url.startswith("https://")
        trans = (TimeoutSafeTransport if secure else TimeoutTransport)(timeout=settings.odoo_timeout_seconds)
        self.common = xmlrpc.client.ServerProxy(f"{self.url}/xmlrpc/2/common", transport=trans, allow_none=True)
        # each ServerProxy gets separate transport (no shared connection state)
        trans2 = (TimeoutSafeTransport if secure else TimeoutTransport)(timeout=settings.odoo_timeout_seconds)
        self.object = xmlrpc.client.ServerProxy(f"{self.url}/xmlrpc/2/object", transport=trans2, allow_none=True)
        self.uid = None
        self.company_ids = None
        self.default_company_id = None

    def authenticate(self):
        try:
            uid = self.common.authenticate(self.database, self.login, self.password, {})
            if not uid:
                raise OdooError("Autenticación rechazada")
            self.uid = uid
            users = self._execute("res.users", "read", [[uid]], {"fields": ["company_ids", "company_id"]})
            if not users:
                raise OdooError("No se puede consultar las compañías del usuario")
            self.company_ids = set(users[0].get("company_ids") or [])
            self.default_company_id = relation_id(users[0].get("company_id"))
            if not self.company_ids:
                raise OdooError("El usuario Odoo no tiene compañías accesibles")
            return self
        except OdooError:
            raise
        except (xmlrpc.client.Fault, xmlrpc.client.ProtocolError, OSError, ValueError) as exc:
            raise OdooError(f"Fallo XML-RPC ({type(exc).__name__})") from None

    def _execute(self, model, method, args, kwargs):
        if model not in ALLOWED_MODELS or method not in ALLOWED_METHODS:
            raise OdooError("Consulta no permitida")
        if self.uid is None:
            raise OdooError("Autentica antes de consultar")
        try:
            return self.object.execute_kw(self.database, self.uid, self.password, model, method, args, kwargs)
        except (xmlrpc.client.Fault, xmlrpc.client.ProtocolError, OSError, ValueError) as exc:
            raise OdooError(f"Consulta {model}.{method} fallida ({type(exc).__name__})") from None

    def catalog(self, company_id=None, kind="remote_work"):
        """Bounded read-only picker data, limited to the Odoo user's companies.

        Individual access errors do not hide other selectors (e.g. employees may
        be restricted even when the user can read projects).
        """
        if kind not in {"ecommerce", "installations", "remote_work"}:
            raise OdooError("Tipo de control no admitido")
        selected = company_id if company_id is not None else self.default_company_id
        self.context(selected)  # Reject companies outside authenticated Odoo user.
        result = {"companies": [], "users": [], "employees": [], "projects": [],
                  "warnings": [], "truncated": []}
        specs = (
            ("companies", "res.company", [("id", "in", sorted(self.company_ids))], selected),
            ("users", "res.users", [("active", "=", True), ("company_ids", "in", [selected])], selected),
            ("employees", "hr.employee", [("active", "=", True), ("company_id", "=", selected)], selected),
            ("projects", "project.project", [("active", "=", True)], selected),
        )
        permitted_sections = ({"companies"} if kind == "ecommerce" else
                              {"companies", "projects"} if kind == "installations" else
                              {"companies", "users", "employees", "projects"})
        limit = 501  # One extra row reveals incomplete dropdowns.
        for name, model, domain, scope in specs:
            if name not in permitted_sections:
                continue
            try:
                rows = self._execute(model, "search_read", [self._domain(model, domain, scope)], {
                    "fields": ["id", "name"], "limit": limit, "order": "name asc, id asc",
                    "context": self.context(scope),
                })
                result[name] = [{"id": row["id"], "name": row.get("name") or str(row["id"])}
                                for row in rows[:500] if type(row.get("id")) is int]
                if len(rows) > 500:
                    result["truncated"].append(name)
            except OdooError:
                result["warnings"].append(name)
        return result

    def ecommerce_options(self, model, query='', company_id=None):
        """On-demand product/category search; no arbitrary model or domain input."""
        selected = company_id if company_id is not None else self.default_company_id
        ctx = self.context(selected)
        if model not in ('products', 'categories'):
            raise OdooError('Selector no permitido')
        target = 'product.product' if model == 'products' else 'product.category'
        if len(query) > 80:
            raise OdooError('Consulta demasiado larga')
        domain = [('active', '=', True)] if model == 'products' else []
        if query.strip():
            domain.append(('name', 'ilike', query.strip()))
        rows = self._execute(target, 'search_read', [self._domain(target, domain, selected)], {
            'fields': ['id', 'display_name'], 'limit': 51,
            'order': 'name asc, id asc', 'context': ctx})
        return {'items': [{'id': item['id'], 'name': item.get('display_name') or str(item['id'])}
                for item in rows[:50] if type(item.get('id')) is int],
                'truncated': len(rows) > 50}

    def project_panel_data(self, project_id: int, company_id=None):
        """One explicitly allowed Odoo *read-only* dashboard method.

        Verify active status, company and record access via search_read first.
        It is intentionally NOT added to the general XML-RPC method allowlist.
        """
        if type(project_id) is not int or project_id <= 0:
            raise OdooError("ID de proyecto inválido")
        ctx = self.context(company_id)  # company membership check
        found, complete = self.rows(
            "project.project", ["id", "active"],
            [("id", "=", project_id), ("active", "=", True)], company_id=company_id,
        )
        if not complete or len(found) != 1 or found[0].get("id") != project_id or not found[0].get("active"):
            raise OdooError("Proyecto activo no disponible en esta compañía")
        try:
            # Standard Odoo 18 project dashboard data, read-only. The method
            # derives figures using installed Odoo modules; it does NOT write.
            return self.object.execute_kw(
                self.database, self.uid, self.password, "project.project",
                "get_panel_data", [[project_id]],
                {"context": {**ctx, "lang": "es_ES"}},
            )
        except (xmlrpc.client.Fault, xmlrpc.client.ProtocolError, OSError, ValueError, TypeError) as exc:
            raise OdooError(f"No se pudo consultar rentabilidad en Odoo ({type(exc).__name__})") from None

    def context(self, company_id=None, *, archived=False):
        company_id = company_id if company_id is not None else self.default_company_id
        if company_id is not None and company_id not in (self.company_ids or set()):
            raise OdooError("La compañía no está autorizada para este usuario Odoo")
        ctx = {}
        if company_id is not None:
            ctx["allowed_company_ids"] = [company_id]
        if archived:
            ctx["active_test"] = False
        return ctx

    def _domain(self, model, domain, company_id):
        # Never rely on allowed_company_ids alone as a substitute for a company domain.
        target = company_id if company_id is not None else self.default_company_id
        if target is not None and model in {"sale.order", "project.project", "project.task", "purchase.order", "account.analytic.line",
                                                "sale.order.line", "account.move", "account.move.line"}:
            return list(domain or []) + [("company_id", "=", target)]
        if target is not None and model in {'product.product', 'product.template'}:
            return ['|', ('company_id', '=', False), ('company_id', '=', target), *(domain or [])]
        return list(domain or [])

    def recent_orders(self, fields, domain, company_id=None, *, limit=5000):
        """Latest order IDs only; cap in Odoo *before* reading headers/lines.

        The extra ID detects truncation without search_count on entire history.
        No offset pagination of a changing full-history dataset.
        """
        limit = max(1, min(int(limit), settings.max_sync_records))
        actual_domain = self._domain('sale.order', domain, company_id)
        ctx = self.context(company_id)
        ids = self._execute('sale.order', 'search', [actual_domain], {
            'context': ctx, 'order': 'date_order desc, id desc', 'limit': limit + 1})
        chosen = ids[:limit]
        rows = []
        for start in range(0, len(chosen), 250):
            batch, ok = self.rows('sale.order', fields,
                [('id', 'in', chosen[start:start+250])], company_id=company_id)
            if not ok or {r['id'] for r in batch} != set(chosen[start:start+250]):
                raise OdooError('La selección de pedidos cambió durante la lectura; reintenta')
            rows.extend(batch)
        # Stable order for downstream aggregation; ID sort is independent of Odoo response order.
        by_id = {row['id']: row for row in rows}
        return [by_id[i] for i in chosen], len(ids) <= limit

    def count(self, model, domain=None, company_id=None, *, archived=False):
        return self._execute(model, "search_count", [self._domain(model, domain, company_id)], {"context": self.context(company_id, archived=archived)})

    def fields(self, model):
        return self._execute(model, "fields_get", [], {"attributes": ["type", "relation", "store"]})

    def rows(self, model, fields, domain=None, company_id=None, *, archived=False):
        # Validate field names, avoid accepting arbitrary user-origin field selection.
        if not fields or not all(re.fullmatch(r"[a-z][a-z0-9_]*", f) for f in fields):
            raise OdooError("Lista de campos inválida")
        domain = self._domain(model, domain, company_id)
        total = self._execute(model, "search_count", [domain], {"context": self.context(company_id, archived=archived)})
        complete = total <= settings.max_sync_records
        out = []
        for offset in range(0, min(total, settings.max_sync_records), 500):
            page = self._execute(model, "search_read", [domain], {
                "fields": fields, "limit": min(500, settings.max_sync_records - offset), "offset": offset,
                "order": "id asc", "context": self.context(company_id, archived=archived)
            })
            out.extend(page)
            if not page:
                complete = False
                break
        return out, complete


def relation_id(value):
    if isinstance(value, (list, tuple)) and value:
        return value[0]
    return value if type(value) is int else None


def analytic_ids(distribution):
    """Return (set(ids), ambiguous), even for '123,456' multi-plan keys."""
    ids = set()
    ambiguous = False
    if not isinstance(distribution, dict):
        return ids, False
    if len(distribution) > 1:
        ambiguous = True
    for key, weight in distribution.items():
        parts = str(key).split(",")
        if len(parts) > 1 or weight != 100:
            ambiguous = True
        for part in parts:
            if part.strip().isdigit():
                ids.add(int(part.strip()))
            else:
                ambiguous = True
    return ids, ambiguous
