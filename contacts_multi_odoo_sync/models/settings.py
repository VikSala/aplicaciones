from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from ..daily_schedule import clock_minutes, next_daily
from ..engine import name_client, Client, Issue, endpoint, error_text, guard, IDENTITY, PARTNER

ADMIN = 'base.group_system'


def admin(env):
    if not env.user.has_group(ADMIN):
        raise AccessError('Se requiere acceso a Ajustes.')


def notice(message):
    return {'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {'message': message, 'type': 'success', 'sticky': False}}


class Config(models.Model):
    _name = 'ocos.config'
    _description = 'Ajustes de sincronización de contactos'
    _rec_name = 'company_id'

    company_id = fields.Many2one('res.company', required=True, default=lambda s: s.env.company)
    user_ids = fields.Many2many('res.users', string='Autores', domain=[('share', '=', False)])
    target_ids = fields.One2many('ocos.target', 'config_id', string='Odoos de destino')
    total = fields.Integer(compute='_count', string='Destinos habilitados')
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
        return dict(type='ir.actions.act_window', name='Ajustes de Contactos', res_model=self._name,
                    res_id=cfg.id, view_mode='form', target='current')


class Credential(models.Model):
    _name = 'ocos.credential'
    _description = 'Credencial privada del servicio de contactos'
    _log_access = False

    target_id = fields.Many2one('ocos.target', ondelete='cascade', required=True)
    secret = fields.Char(required=True, trim=False, copy=False)
    _sql_constraints = [('key_target', 'unique(target_id)', 'Ya existe una credencial para este destino.')]


class Target(models.Model):
    _name = 'ocos.target'
    _description = 'Destino de sincronización de contactos'

    name = fields.Char('Nombre', required=True)
    config_id = fields.Many2one('ocos.config', required=True, ondelete='restrict', groups=ADMIN)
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
    legacy = fields.Boolean('Reconocer ORIGEN_ID del script anterior', default=True, groups=ADMIN)
    banks = fields.Boolean('Sincronizar cuentas bancarias', default=True, groups=ADMIN)
    images = fields.Boolean('Sincronizar imagen', groups=ADMIN)
    trade_field = fields.Char('Campo técnico del nombre comercial', groups=ADMIN)
    sales_ids = fields.One2many('ocos.sales', 'target_id', string='Comerciales', groups=ADMIN)
    last_ok = fields.Datetime('Último envío sin errores', readonly=True)
    _sql_constraints = [('unique_endpoint', 'unique(url,db,remote_company,company_id)',
                         'Ya se ha configurado este destino.')]

    def _blank(self):
        for rec in self:
            rec.password = False

    def _has_credential(self):
        for rec in self:
            rec.has_key = bool(rec.id and self.env['ocos.credential'].sudo().search_count(
                [('target_id', '=', rec.id)]))

    def _keep(self):
        pass  # The secret is extracted before ORM create/write.

    def _credential(self):
        return self.env['ocos.credential'].sudo().search([('target_id', '=', self.id)], limit=1)

    def _save_password(self, password):
        if password:
            cred = self._credential()
            if cred:
                cred.write({'secret': password})
            else:
                self.env['ocos.credential'].sudo().create({'target_id': self.id, 'secret': password})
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

    @api.constrains('trade_field', 'remote_company')
    def _validate(self):
        for rec in self:
            f = rec.trade_field
            if f and (f not in self.env[PARTNER]._fields or self.env[PARTNER]._fields[f].type != 'char'
                      or f in ('ref', 'vat', 'name', 'email')):
                raise ValidationError('Indique un campo de texto válido del nombre comercial.')
            if rec.remote_company < 0:
                raise ValidationError('El ID debe ser positivo o cero.')

    def _client(self):
        self.ensure_one()
        base = self.env['ir.config_parameter'].sudo().get_param('web.base.url', '')
        if self.db == self.env.cr.dbname and self.url == base.rstrip('/').lower():
            raise Issue('El origen y el destino coinciden.')
        client = Client(self.url, self.db, self.login, self._credential().secret, self.remote_company)
        if 'ocos_can_sync' in client.fields(PARTNER):
            raise Issue('El destino también tiene el módulo de origen. Compruebe que no es la misma base.')
        return name_client(client, self.env)

    def action_test(self):
        admin(self.env)
        self.ensure_one()
        try:
            client = self._client()
            if 'user_ids' not in client.fields(PARTNER):
                raise Issue('Falta acceso a los usuarios asociados a las fichas.')
            client.find(PARTNER, [], IDENTITY, 1)
            for line in self.sales_ids:
                if not client.find('res.users', [('login', '=', line.login), ('active', '=', True),
                                                 ('share', '=', False)], ['id']):
                    raise Issue('Hay un comercial de destino sin usuario interno activo.')
        except Exception as exc:
            raise UserError(error_text(exc)) from None
        return notice('Conexión correcta. Lectura comprobada en compañía %s.' % client.company)

    def action_bind(self):
        admin(self.env)
        return dict(type='ir.actions.act_window', res_model='ocos.bind', name='Vincular ficha',
                    target='new', view_mode='form', context={'default_target_id': self.id})


class Sales(models.Model):
    _name = 'ocos.sales'
    _description = 'Equivalencia de comerciales'

    target_id = fields.Many2one('ocos.target', ondelete='cascade', required=True)
    user_id = fields.Many2one('res.users', string='Comercial de origen', required=True)
    login = fields.Char('Login de destino', required=True)
    _sql_constraints = [('one_sales', 'unique(target_id,user_id)', 'Comercial ya configurado.')]


class Bind(models.TransientModel):
    _name = 'ocos.bind'
    _description = 'Vinculación manual verificada'

    target_id = fields.Many2one('ocos.target', required=True, string='Destino')
    partner_id = fields.Many2one(PARTNER, required=True, string='Contacto local')
    remote_id = fields.Integer('ID remoto', required=True)
    expected_name = fields.Char('Nombre exacto en español en destino', required=True)
    replace_link = fields.Boolean('Sustituir el vínculo anterior tras revisar ambas fichas')

    def action_link(self):
        self.ensure_one()
        admin(self.env)
        self.target_id.check_access('write')
        self.partner_id.check_access('read')
        if not self.partner_id._ocos_allowed(self.target_id.company_id):
            raise UserError('Ficha local protegida o de otra compañía.')
        try:
            client = self.target_id._client()
            row = guard(client, client.one(PARTNER, self.remote_id, IDENTITY))
            if row['name'] != self.expected_name:
                raise Issue('El nombre en español del destino no coincide.')
        except Exception as exc:
            raise UserError(error_text(exc)) from None
        links = self.env['ocos.link'].sudo()
        old = links.search([('target_id', '=', self.target_id.id), ('source_id', '=', self.partner_id.id)])
        if old:
            if not self.replace_link:
                raise UserError('Esta ficha ya tiene un vínculo. Revíselo antes de sustituirlo.')
            if self.env['ocos.run'].sudo().search_count([('company_id','=',self.target_id.company_id.id),
                                                         ('state','in',['queued','running'])]):
                raise UserError('Espere a que finalice el envío.')
            old.unlink()
        links.create(dict(target_id=self.target_id.id,
            source_id=self.partner_id.id, remote_id=self.remote_id, stamp=row['create_date']))
        self.partner_id._ocos_mark()
        return notice('Vínculo registrado. Puede sincronizar la ficha.')
