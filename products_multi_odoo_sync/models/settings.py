from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from ..catalog import (DEFAULT_OPTIMA_EXCLUDED_DOMAIN, optima_enabled, optima_host,
                       optima_partner, verified_vendor)
from ..daily_schedule import clock_minutes, next_daily
from ..engine import NAME_LANG, name_client, Client, Issue, endpoint, error_text, guard, IDENTITY, TEMPLATE

ADMIN = 'base.group_system'


def admin(env):
    if not env.user.has_group(ADMIN):
        raise AccessError('Se requiere acceso a Ajustes.')


def notice(message):
    return {'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {'message': message, 'type': 'success', 'sticky': False}}


class Config(models.Model):
    _name = 'opos.config'
    _description = 'Ajustes de sincronización de productos'
    _rec_name = 'company_id'

    company_id = fields.Many2one('res.company', required=True, default=lambda s: s.env.company)
    user_ids = fields.Many2many('res.users', string='Autores', domain=[('share', '=', False)])
    target_ids = fields.One2many('opos.target', 'config_id', string='Odoos de destino')
    total = fields.Integer(compute='_count', string='Destinos habilitados')
    optima_excluded_domain = fields.Char(
        'Dominio sin tarifa adicional de Óptima', default=DEFAULT_OPTIMA_EXCLUDED_DOMAIN,
        required=True, help='Solo al crear productos se añade la tarifa de Óptima en los demás destinos. '
                            'Se compara el dominio exacto de cada destino, sin protocolo ni puerto.')
    automatic = fields.Boolean('Sincronizar automáticamente')
    runner_id = fields.Many2one('res.users', string='Ejecutar como', default=lambda s: s.env.user)
    daily_hour = fields.Float(
        'Hora diaria', default=3.0, required=True,
        help='Hora y minutos en la zona horaria del usuario de «Ejecutar como». '
             'Si no tiene una zona configurada se usa Europe/Madrid.')
    last_auto_at = fields.Datetime('Última ejecución automática', readonly=True, copy=False)
    next_run = fields.Datetime(
        'Próxima ejecución', compute='_compute_next_run', store=True, readonly=True,
        help='Odoo muestra la fecha en la zona horaria de quien consulta los ajustes.')
    _sql_constraints = [('one_config', 'unique(company_id)', 'Ya hay ajustes para esta compañía.')]

    @api.constrains('daily_hour')
    def _check_daily_hour(self):
        for rec in self:
            try:
                clock_minutes(rec.daily_hour)
            except ValueError as exc:
                raise ValidationError(str(exc)) from None

    @api.depends('automatic', 'daily_hour', 'runner_id', 'runner_id.tz', 'last_auto_at')
    def _compute_next_run(self):
        now = fields.Datetime.now()
        for rec in self:
            if not rec.automatic or not rec.runner_id:
                rec.next_run = False
                continue
            try:
                rec.next_run = next_daily(now, rec.daily_hour, rec.runner_id.tz, rec.last_auto_at)
            except ValueError as exc:
                raise ValidationError(str(exc)) from None

    @api.depends('target_ids.enabled')
    def _count(self):
        for rec in self:
            rec.total = len(rec.target_ids.filtered('enabled'))

    @api.constrains('optima_excluded_domain')
    def _check_optima_domain(self):
        for rec in self:
            try:
                optima_host(rec.optima_excluded_domain)
            except Issue as exc:
                raise ValidationError('Dominio sin tarifa adicional de Óptima. ' + str(exc)) from None

    @api.constrains('runner_id', 'automatic', 'company_id')
    def _check_runner(self):
        for rec in self:
            if rec.automatic and (not rec.runner_id or rec.runner_id.share or
                                  rec.company_id not in rec.runner_id.company_ids):
                raise ValidationError('Seleccione un usuario interno de la compañía.')

    def write(self, vals):
        if 'company_id' in vals and any(r.company_id.id != vals['company_id'] for r in self):
            raise UserError('La compañía de origen de estos ajustes es fija.')
        return super().write(vals)

    @api.model
    def action_settings(self):
        admin(self.env)
        cfg = self.search([('company_id', '=', self.env.company.id)], limit=1) or self.create({})
        return dict(type='ir.actions.act_window', name='Ajustes de Productos', res_model=self._name,
                    res_id=cfg.id, view_mode='form', target='current')


class Credential(models.Model):
    _name = 'opos.credential'
    _description = 'Credencial privada del servicio de productos'
    _log_access = False

    target_id = fields.Many2one('opos.target', ondelete='cascade', required=True)
    secret = fields.Char(required=True, trim=False, copy=False)
    _sql_constraints = [('key_target', 'unique(target_id)', 'Ya existe una credencial para este destino.')]


class Target(models.Model):
    _name = 'opos.target'
    _description = 'Destino de sincronización de productos'

    name = fields.Char('Nombre', required=True)
    config_id = fields.Many2one('opos.config', required=True, ondelete='restrict', groups=ADMIN)
    company_id = fields.Many2one(related='config_id.company_id', store=True, index=True)
    enabled = fields.Boolean('Habilitado', default=False)
    url = fields.Char('URL del destino', required=True, groups=ADMIN,
        help='URL base HTTP o HTTPS, por ejemplo http://odoo:8069 o https://odoo.ejemplo.es. '
             'HTTP transmite la contraseña y los datos sin cifrar. Use HTTPS si la conexión pasa por Internet.')
    db = fields.Char('Base de datos', required=True, groups=ADMIN)
    login = fields.Char('Usuario técnico', required=True, groups=ADMIN)
    remote_company = fields.Integer('ID de compañía remota', default=0, groups=ADMIN)
    password = fields.Char(
        'Password', compute='_blank', inverse='_keep', groups=ADMIN, trim=False, copy=False,
        help='Contraseña del usuario técnico en el Odoo de destino. Deje el campo vacío para conservar la credencial actual.')
    has_key = fields.Boolean(
        'Credencial guardada', compute='_has_credential', groups=ADMIN,
        help='Indica que se ha guardado un valor. Use Probar conexión para comprobarlo.')
    price_mode = fields.Selection([('source', 'Copiar el PVP de origen'),
        ('zero_new', 'Alta a cero y actualizaciones desde origen'),
        ('local', 'Conservar PVP local y dar de alta a cero')],
        required=True, default='source', string='Precio de venta', groups=ADMIN)
    costs = fields.Boolean('Sincronizar costes', default=True, groups=ADMIN)
    images = fields.Boolean('Imagen principal e iconos', default=True, groups=ADMIN)
    gallery = fields.Boolean('Galería de imágenes y vídeos', default=True, groups=ADMIN)
    web = fields.Boolean('Categorías y disponibilidad web', default=True, groups=ADMIN)
    publish_web = fields.Boolean('Copiar la publicación en la tienda', groups=ADMIN)
    legacy_stock = fields.Boolean('Usar umbral 100000 y mostrar disponibilidad en altas', groups=ADMIN)
    vendors = fields.Boolean('Tarifas de proveedores', default=True, groups=ADMIN)
    excluded_ids = fields.Many2many('res.partner', string='Proveedores excluidos', groups=ADMIN)
    vendor_match_ids = fields.One2many(
        'opos.vendor.match', 'target_id', string='Equivalencias de proveedores', groups=ADMIN, copy=False)
    clean_lines = fields.Boolean('Retirar líneas vinculadas de tarifa y galería eliminadas', groups=ADMIN)
    language = fields.Char('Idioma común', default=NAME_LANG, required=True, groups=ADMIN,
                           help='Idioma de los textos del producto. Las búsquedas por nombre usan siempre es_ES.')
    last_ok = fields.Datetime('Último envío sin errores', readonly=True)
    _sql_constraints = [('unique_endpoint', 'unique(url,db,remote_company,company_id)',
                         'Ya se ha configurado este destino.')]

    def _blank(self):
        for rec in self:
            rec.password = False

    def _has_credential(self):
        for rec in self:
            rec.has_key = bool(rec.id and self.env['opos.credential'].sudo().search_count(
                [('target_id', '=', rec.id)]))

    def _keep(self):
        pass  # The secret is extracted before ORM create/write.

    def _credential(self):
        return self.env['opos.credential'].sudo().search([('target_id', '=', self.id)], limit=1)

    def _save_password(self, password):
        if password:
            cred = self._credential()
            if cred:
                cred.write({'secret': password})
            else:
                self.env['opos.credential'].sudo().create({'target_id': self.id, 'secret': password})
            self.invalidate_recordset(['password', 'has_key'])
        if self.enabled and not self._credential().secret:
            raise ValidationError('Introduzca la contraseña del usuario técnico antes de habilitar el destino.')

    @api.model_create_multi
    def create(self, vals_list):
        admin(self.env)
        clean = [dict(v) for v in vals_list]
        passwords = [v.pop('password', False) for v in clean]
        for vals in clean:
            try:
                vals['url'] = endpoint(vals.get('url') or '')
            except Issue as exc:
                raise ValidationError(str(exc)) from None
        records = super().create(clean)
        for rec, password in zip(records, passwords):
            rec._save_password(password)
        return records

    def write(self, vals):
        vals = dict(vals)
        if set(vals) - {'last_ok'}:
            admin(self.env)
        password = vals.pop('password', False)
        for rec in self:
            if any(k in vals and vals[k] != rec[k] for k in ('url', 'db', 'remote_company')) or (
                    'config_id' in vals and vals['config_id'] != rec.config_id.id):
                raise UserError('El destino es fijo para proteger sus vínculos. Cree otra conexión.')
        result = super().write(vals)
        if password or vals.get('enabled'):
            for rec in self:
                rec._save_password(password)
        return result

    @api.constrains('remote_company','language')
    def _validate_endpoint(self):
        for rec in self:
            if rec.remote_company < 0:
                raise ValidationError('El ID debe ser positivo o cero.')
            if not self.env['res.lang'].search_count([('code', '=', rec.language)]):
                raise ValidationError('Active este idioma en origen o indique otro idioma común.')

    def _optima_enabled(self):
        self.ensure_one()
        return optima_enabled(self.url, self.config_id.optima_excluded_domain)

    def _client(self):
        self.ensure_one()
        base = self.env['ir.config_parameter'].sudo().get_param('web.base.url', '')
        if self.db == self.env.cr.dbname and self.url == base.rstrip('/').lower():
            raise Issue('El origen y el destino coinciden.')
        client = Client(self.url, self.db, self.login, self._credential().secret, self.remote_company)
        if 'opos_can_sync' in client.fields(TEMPLATE):
            raise Issue('El destino también tiene el módulo de origen. Compruebe que no es la misma base.')
        client = name_client(client, self.env)
        if self.language != NAME_LANG:
            domain = [('code', '=', self.language), ('active', '=', True)]
            if not self.env['res.lang'].search(domain, limit=1):
                raise Issue('El idioma de los textos del producto no está activo en origen.')
            if not client.find('res.lang', domain, ['id'], limit=1):
                raise Issue('El idioma de los textos del producto no está activo en destino.')
        return client

    def action_test(self):
        admin(self.env)
        self.ensure_one()
        try:
            client = self._client()
            client.find(TEMPLATE, [], IDENTITY, 1)
            client.find('product.product', [], ['product_tmpl_id', 'default_code'], 1)
            if self.vendors:
                client.find('product.supplierinfo', [], ['product_tmpl_id', 'partner_id', 'price'], 1)
                for match in self.vendor_match_ids:
                    if match.partner_id not in self.excluded_ids:
                        verified_vendor(client, match.partner_id.id, match.partner_id.vat, match.remote_id)
            if self._optima_enabled():
                partner_id = optima_partner(client)
                client.find('product.supplierinfo', [('partner_id', '=', partner_id)], ['id'], 1)
                status = 'Tarifa adicional de Óptima en altas. Contacto ID %s.' % partner_id
            else:
                status = 'Dominio excluido de la tarifa adicional de Óptima.'
        except Exception as exc:
            raise UserError(error_text(exc)) from None
        return notice('Conexión correcta. Compañía ID %s. %s' % (client.company, status))

    def action_bind(self):
        admin(self.env)
        return dict(type='ir.actions.act_window', res_model='opos.bind', name='Vincular ficha',
                    target='new', view_mode='form', context={'default_target_id': self.id})


class VendorMatch(models.Model):
    _name = 'opos.vendor.match'
    _description = 'Equivalencia de proveedor por destino'
    _rec_name = 'partner_id'

    target_id = fields.Many2one('opos.target', required=True, index=True, ondelete='cascade')
    partner_id = fields.Many2one('res.partner', string='Proveedor de origen', required=True,
                                 ondelete='restrict')
    remote_id = fields.Integer('ID del contacto en destino', required=True,
                               help='ID de la ficha de Contactos en el Odoo de destino.')
    _sql_constraints = [
        ('one_source', 'unique(target_id, partner_id)', 'Este proveedor ya tiene una equivalencia en el destino.'),
        ('valid_remote', 'CHECK(remote_id > 0)', 'Indique un ID de contacto mayor que cero.'),
    ]

    @api.constrains('partner_id', 'target_id')
    def _check_partner(self):
        for rec in self:
            if not rec.partner_id.vat:
                raise ValidationError('El proveedor de origen debe tener NIF.')
            if rec.partner_id.company_id and rec.partner_id.company_id != rec.target_id.company_id:
                raise ValidationError('El proveedor de origen pertenece a otra compañía.')


class Bind(models.TransientModel):
    _name = 'opos.bind'
    _description = 'Vinculación manual verificada'

    target_id = fields.Many2one('opos.target', required=True, string='Destino')
    template_id = fields.Many2one(TEMPLATE, required=True, string='Producto local')
    remote_id = fields.Integer('ID remoto', required=True)
    expected_name = fields.Char('Nombre exacto en español en destino', required=True)
    replace_link = fields.Boolean('Sustituir el vínculo anterior tras revisar ambas fichas')

    def action_link(self):
        self.ensure_one()
        admin(self.env)
        self.target_id.check_access('write')
        self.template_id.check_access('read')
        if not self.template_id._opos_allowed(self.target_id.company_id):
            raise UserError('El producto pertenece a otra compañía.')
        try:
            client = self.target_id._client()
            row = guard(client, client.one(TEMPLATE, self.remote_id, IDENTITY))
            if row['name'] != self.expected_name:
                raise Issue('El nombre en español del destino no coincide.')
        except Exception as exc:
            raise UserError(error_text(exc)) from None
        links = self.env['opos.link'].sudo()
        old = links.search([('target_id', '=', self.target_id.id), ('source_id', '=', self.template_id.id)])
        if old:
            if not self.replace_link:
                raise UserError('Esta ficha ya tiene un vínculo. Revíselo antes de sustituirlo.')
            if self.env['opos.run'].sudo().search_count([('company_id','=',self.target_id.company_id.id),
                                                         ('state','in',['queued','running'])]):
                raise UserError('Espere a que finalice el envío.')
            old.unlink()
        links.create(dict(target_id=self.target_id.id,
            source_id=self.template_id.id, remote_id=self.remote_id, stamp=row['create_date'], codes=[]))
        self.template_id._opos_mark()
        return notice('Vínculo registrado. Puede sincronizar la ficha.')
