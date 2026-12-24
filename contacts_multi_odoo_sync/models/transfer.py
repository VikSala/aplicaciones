import xmlrpc.client as rpc
from odoo.exceptions import AccessError
from ..engine import (NAME_LANG, PARTNER, IDENTITY, Issue, diff, guard, match, reconcile_banks, remove,
                      unique, error_text, push, confirm_deleted_contact)

BASIC = ('name', 'street', 'street2', 'city', 'zip', 'vat', 'function', 'phone', 'mobile',
         'email', 'website', 'lang', 'comment', 'is_company', 'type', 'active')
PROPERTIES = {
    'property_payment_term_id': 'account.payment.term',
    'property_supplier_payment_term_id': 'account.payment.term',
    'property_account_position_id': 'account.fiscal.position',
    'property_product_pricelist': 'product.pricelist',
}


class Transfer:
    """One company, one destination and one restricted local user per batch."""
    def __init__(self, job, local):
        self.target = job.target_id
        self.local = local
        self.client = self.target._client()
        self.preview = job.run_id.preview
        self.allow_recreate = job.run_id.mode == 'single' and not job.run_id.automatic
        self.links = job.env['ocos.link']
        self.company = job.run_id.company_id
        self.uuid = job.env['ir.config_parameter'].get_param('database.uuid')
        self.meta = self.client.fields(PARTNER)
        self.resolved = {}

    def link(self, pid):
        return self.links.search([('target_id', '=', self.target.id), ('source_id', '=', pid)], limit=1)

    def delete(self, pid):
        link = self.link(pid)
        if not link:
            return 'skip', 'Baja sin vínculo previo. No se toca el destino.'
        result = remove(self.client, link.remote_id, link.stamp, self.preview)
        if not self.preview:
            link.unlink()
        return result

    def resolve(self, model, domain, label):
        key = (model, repr(domain))
        if key in self.resolved:
            return self.resolved[key]
        rows = self.client.find(model, domain, ['id'])
        row = unique(rows, label)
        if not row:
            raise Issue('Sin equivalencia para %s.' % label)
        self.resolved[key] = row['id']
        return row['id']

    def _fiscal_position(self, rec):
        """Compare only the names displayed in Spanish, irrespective of either user's locale."""
        model = 'account.fiscal.position'
        key = (model, rec.id, self.client.company)
        if key in self.resolved:
            return self.resolved[key]
        label = f'Posición fiscal (ID de origen {rec.id}, compañía de destino {self.client.company})'
        client = self.client
        if not {'name', 'active', 'company_id'}.issubset(client.fields(model)):
            raise Issue(f'{label}. Revise el acceso del usuario técnico a nombre, estado y compañía.')
        name = rec.with_context(lang=NAME_LANG).name
        if not name or not name.strip():
            raise Issue(f'{label}. Revise el nombre en español de la posición fiscal de origen.')
        scope = [('name', '=', name), ('company_id', 'in', [False, self.client.company])]
        rows = client.find(model, scope + [('active', '=', True)], ['id', 'name'], limit=2)
        if len(rows) > 1:
            raise Issue(f'{label}. Hay varias coincidencias activas por nombre en español.')
        if not rows:
            if client.find(model, scope + [('active', '=', False)], ['id'], limit=1):
                raise Issue(f'{label}. Solo se encontró una coincidencia archivada en español.')
            raise Issue(f'{label}. No hay coincidencia activa por nombre en español. Revise el nombre, '
                        'la compañía y los permisos de lectura en destino.')
        if rows[0].get('name') != name:
            raise Issue(f'{label}. No coincide el nombre en español devuelto por el destino.')
        self.resolved[key] = rows[0]['id']
        return self.resolved[key]

    def values(self, p, parent, warnings):
        keys = list(BASIC)
        if self.target.images:
            keys.append('image_1920')
        if self.target.trade_field:
            keys.append(self.target.trade_field)
        vals = {'parent_id': parent}
        for key in keys:
            if key not in self.meta or key not in p._fields:
                warnings.append('Campo ausente: ' + key)
                continue
            try:
                value = p[key]
                vals[key] = value.decode('ascii') if isinstance(value, bytes) else value or False
            except Exception as exc:
                raise Issue(f'Lectura en origen · {PARTNER} · Campo {key}. {error_text(exc)}') from None
        for key, model in dict(PROPERTIES, user_id='res.users', country_id='res.country',
                               state_id='res.country.state').items():
            if key not in p._fields:
                continue
            try:
                rec = p[key]
                if key not in self.meta:
                    if rec:
                        warnings.append('Campo ausente: ' + key)
                    continue
                if not rec:
                    vals[key] = False
                    continue
                if key == 'property_account_position_id':
                    vals[key] = self._fiscal_position(rec)
                    continue
                if key == 'user_id':
                    mapping = self.target.sales_ids.filtered(lambda s: s.user_id.id == rec.id)
                    login = mapping.login if mapping else rec.login
                    if not login:
                        raise Issue('Asigne una equivalencia al comercial.')
                    domain = [('login', '=', login), ('active', '=', True), ('share', '=', False),
                              ('company_ids', 'in', [self.client.company])]
                elif key == 'country_id':
                    domain = [('code', '=', rec.code)]
                elif key == 'state_id':
                    domain = [('code', '=', rec.code), ('country_id.code', '=', rec.country_id.code)]
                else:
                    domain = [('name', '=', rec.name)]
                    if key == 'property_product_pricelist':
                        domain.append(('currency_id.name', '=', rec.currency_id.name))
                    remote = self.client.fields(model)
                    if 'active' in remote:
                        domain.append(('active', '=', True))
                    if 'company_id' in remote:
                        domain.append(('company_id', 'in', [False, self.client.company]))
                vals[key] = self.resolve(model, domain, key)
            except (Issue, rpc.Fault, AccessError) as exc:
                if key == 'property_account_position_id' and isinstance(exc, AccessError):
                    warnings.append('Posición fiscal · Revise los permisos de lectura del usuario de origen.')
                else:
                    warnings.append('%s: %s' % (key, error_text(exc)))
        if 'country_id' not in vals or 'state_id' not in vals:
            vals.pop('state_id', None)
            vals.pop('country_id', None)
        return vals

    def tags(self, p, remote, changes):
        if 'category_id' not in self.meta:
            return
        desired = set()
        for tag in p.category_id:
            domain = [('name', '=', tag.name)]
            if tag.parent_id:
                domain.append(('parent_id.name', '=', tag.parent_id.name))
            else:
                domain.append(('parent_id', '=', False))
            desired.add(self.resolve('res.partner.category', domain, 'etiqueta'))
        if desired != set(remote.get('category_id', [])):
            changes['category_id'] = [[6, 0, sorted(desired)]]

    def _parent(self, p):
        if not p.parent_id:
            return False
        link = self.link(p.parent_id.id)
        if not link and self.preview:
            parent = p.parent_id
            parent.check_access('read')
            if not parent._ocos_allowed(self.company):
                raise Issue('Empresa matriz protegida.')
            values = {k: parent[k] for k in ('name', 'vat', 'email', 'type', 'is_company')}
            values['parent_id'] = self._parent(parent)
            row = match(self.client, parent.id, 'SYNC_%s_%s' % (self.uuid, parent.id),
                        values, self.target.legacy)
            if row:
                return row['id']
            raise Issue('La matriz aún no existe en destino. Simule la filial tras el alta de la matriz.')
        if not link:
            raise Issue('Sin vínculo de la empresa matriz. Sincronice primero la matriz y reintente.')
        parent = self.client.one(PARTNER, link.remote_id, IDENTITY)
        if parent is None:
            raise Issue(f'No se encuentra la empresa matriz vinculada (ID remoto {link.remote_id}). '
                        'Revise los permisos y sincronice primero la matriz.')
        guard(self.client, parent, link.stamp)
        return link.remote_id

    def send(self, p):
        warnings, notes = [], []
        link = self.link(p.id)
        vals = self.values(p, self._parent(p), warnings)
        marker = 'SYNC_%s_%s' % (self.uuid, p.id)
        keys = list(set(IDENTITY + list(vals) + ['category_id']))
        deleted_link = None
        if link:
            row = self.client.one(PARTNER, link.remote_id, keys)
            if row is not None:
                guard(self.client, row, link.stamp)
            else:
                confirm_deleted_contact(self.client, link.remote_id)
                if not self.allow_recreate:
                    raise Issue(f'El contacto remoto ID {link.remote_id} ya no existe. '
                                'Para volver a crearlo use «Solo el contacto abierto» en este destino.')
                # Keep the saved link until the new ID is verified. Ignore its old
                # bank IDs even in preview, since they belong to the deleted record.
                deleted_link, link = link, None
                notes.append(f'Contacto anterior ID {deleted_link.remote_id} eliminado en destino')
        if not link:
            row = match(self.client, p.id, marker, vals, self.target.legacy)
            if row:
                if deleted_link:
                    raise Issue(f"El vínculo anterior apunta al ID {deleted_link.remote_id}, "
                                f"pero hay una coincidencia en destino con el ID {row['id']}. "
                                'Revise esa ficha antes de usar «Vincular ficha».')
                if self.links.search_count([('target_id', '=', self.target.id), ('remote_id', '=', row['id'])]):
                    raise Issue('El contacto de destino ya pertenece a otro origen.')
                row = guard(self.client, self.client.one(PARTNER, row['id'], keys), row['create_date'])
                notes.append('Vinculación a ID %s' % row['id'])
        # A name match must not erase a tax identifier missing from the source.
        if row and row.get('vat') and not vals.get('vat'):
            vals.pop('vat', None)
        changes = diff(vals, row) if row else dict(vals, ref=marker)
        try:
            self.tags(p, row or {}, changes)
        except (Issue, rpc.Fault, AccessError) as exc:
            warnings.append('Etiquetas: ' + error_text(exc))
        if row:
            rid = row['id']
            status = 'update' if changes else 'same'
            push(self.client, PARTNER, changes, self.preview, rid)
        else:
            status = 'create'
            rid = push(self.client, PARTNER, changes, self.preview) or False
            if not self.preview:
                try:
                    row = guard(self.client, self.client.one(PARTNER, rid, IDENTITY))
                    if deleted_link and (row['id'] != rid or row['ref'] != marker):
                        raise Issue('No se pudo confirmar la referencia de sincronización del nuevo contacto.')
                except Exception as exc:
                    raise Issue(f'Verificación tras el alta · {PARTNER}. El destino devolvió el ID {rid}. '
                                + error_text(exc)) from None
        if not self.preview and not link:
            try:
                if deleted_link:
                    deleted_link.write(dict(remote_id=rid, stamp=row['create_date'], banks={}))
                    link = deleted_link
                    notes.append(f'Nuevo vínculo con el contacto ID {rid}')
                else:
                    link = self.links.create(dict(target_id=self.target.id, source_id=p.id,
                                                  remote_id=rid, stamp=row['create_date']))
            except Exception as exc:
                raise Issue(f'Vinculación local · ocos.link. El contacto remoto ID {rid} ya existe. '
                            + error_text(exc)) from None
        if changes:
            notes.append(', '.join(sorted(changes)))
        if self.target.banks:
            try:
                Bank = p.env['res.partner.bank'].with_context(active_test=True)
                domain = [('partner_id', '=', p.id)]
                available = Bank.sudo().search(domain)
                previous = (link.banks or {}) if link else {}
                if available or previous:
                    banks = Bank.search(domain)
                    if set(banks.ids) != set(available.ids):
                        raise Issue('Visibilidad parcial de las cuentas en origen.')
                    mapping, moves = reconcile_banks(self.client, rid, banks.mapped('acc_number'),
                                                      previous, self.preview)
                    notes += moves
                    if moves and status == 'same':
                        status = 'update'
                    if not self.preview and link.banks != mapping:
                        link.banks = mapping
            except (Issue, rpc.Fault, AccessError) as exc:
                warnings.append('Bancos: ' + error_text(exc))
        if warnings:
            label = {'create': 'alta', 'update': 'modificación', 'same': 'sin cambios'}[status]
            result = 'Ficha: ' + label
            if not self.preview and status == 'create':
                result = f'Contacto creado en destino (ID {rid}). Revise los pasos pendientes.'
            return 'error', ' / '.join([result] + warnings + notes)
        return status, ' / '.join(notes)
