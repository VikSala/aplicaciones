import base64

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from ..backend import Backend
from ..daily_schedule import clock_minutes, next_daily
from ..commercial import P, T, BASIC, EXTRA, ES, BG, LOCAL
from ..rpc import Client, Issue, endpoint, reason
from ..workbook import FILES

ADMIN = 'base.group_system'
MANAGER = 'stock.group_stock_manager'
CRON = 'stock_commercial_update.cron_commercial'
ACTIVE = ('queued', 'preparing', 'running')
PROTECTED = {'state', 'summary', 'started', 'result', 'result_name', 'requester_id',
             'last_auto_at', 'next_run'}


class Config(models.Model):
    _name = 'ocu.config'
    _description = 'Información comercial'
    _rec_name = 'company_id'

    company_id = fields.Many2one('res.company', required=True, default=lambda s: s.env.company, readonly=True)
    stock = fields.Binary('Stock completo', attachment=True, copy=False)
    stock_name = fields.Char()
    measures = fields.Binary('Sets y rollos', attachment=True, copy=False)
    measures_name = fields.Char()
    page = fields.Binary('SKU Page', attachment=True, copy=False)
    page_name = fields.Char()
    scraped = fields.Binary('Scraped', attachment=True, copy=False)
    scraped_name = fields.Char()
    connection_ids = fields.One2many('ocu.connection', 'config_id', string='Conexiones', groups=ADMIN)
    automatic = fields.Boolean('Sincronizar automáticamente', default=False, copy=False)
    runner_id = fields.Many2one(
        'res.users', string='Ejecutar como', copy=False,
        domain=lambda s: [('share', '=', False)] if s.env.user.has_group(ADMIN) else [('id', '=', s.env.uid)])
    daily_hour = fields.Float(
        'Hora diaria', default=3.0, required=True,
        help='Hora y minutos en la zona horaria del usuario de «Ejecutar como». '
             'Si no tiene una zona configurada se usa Europe/Madrid.')
    last_auto_at = fields.Datetime('Último intento automático', readonly=True, copy=False)
    next_run = fields.Datetime(
        'Próxima ejecución', compute='_compute_next_run', store=True, readonly=True,
        help='Odoo muestra la fecha en la zona horaria de quien consulta los ajustes.')
    state = fields.Selection([('ready', 'Preparado'), ('queued', 'En cola'), ('preparing', 'Validando'),
                              ('running', 'Actualizando'), ('done', 'Completado'), ('error', 'Con incidencias')],
                             default='ready', required=True, readonly=True)
    result = fields.Binary('Excel generado', attachment=True, readonly=True, copy=False)
    result_name = fields.Char(readonly=True)
    summary = fields.Text('Detalle', readonly=True)
    started = fields.Datetime('Último inicio', readonly=True)
    requester_id = fields.Many2one('res.users', 'Solicitante', readonly=True)
    _sql_constraints = [('one_per_company', 'unique(company_id)', 'Ya hay una configuración para esta compañía.')]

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

    @api.onchange('automatic')
    def _onchange_automatic(self):
        if self.automatic and (not self.runner_id or not self.env.user.has_group(ADMIN)):
            self.runner_id = self.env.user

    @api.constrains('runner_id', 'automatic', 'daily_hour')
    def _check_runner(self):
        for rec in self.filtered('automatic'):
            user = rec.runner_id.sudo()
            if user.id != self.env.uid and not self.env.user.has_group(ADMIN):
                raise AccessError('Solo Ajustes puede programar la ejecución en nombre de otro usuario.')
            if (not user or not user.active or user.share or rec.company_id not in user.company_ids
                    or not user.with_user(user).has_group(MANAGER)):
                raise ValidationError('Seleccione un responsable de Inventario activo de la compañía.')

    @api.model
    def open_config(self):
        if not self.env.user.has_group(MANAGER):
            raise AccessError('Se requiere ser responsable de Inventario.')
        rec = self.search([('company_id', '=', self.env.company.id)], limit=1) or self.create({})
        return dict(type='ir.actions.act_window', res_model=self._name, res_id=rec.id,
                    name='Actualizar Información Comercial', view_mode='form', target='current')

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if PROTECTED.intersection(vals) or vals.get('company_id', self.env.company.id) != self.env.company.id:
                raise AccessError('Configuración no válida para la compañía actual.')
        return super().create(vals_list)

    def _lock_idle(self):
        for rec in self:
            rec.check_access('write')
            self.env.cr.execute('SELECT state FROM ocu_config WHERE id=%s FOR UPDATE', (rec.id,))
            if self.env.cr.fetchone()[0] in ACTIVE:
                raise UserError('Hay una actualización en curso. Espere a que finalice.')
            if rec.company_id != self.env.company:
                raise UserError('Cambie a la compañía de estos ajustes.')

    def write(self, vals):
        if PROTECTED.intersection(vals) or 'company_id' in vals:
            raise AccessError('El proceso gestiona estos datos.')
        self._lock_idle()
        return super().write(vals)

    def _status(self, **vals):
        return super(Config, self.sudo()).write(vals)

    def _documents(self):
        self.ensure_one()
        rec = self.with_context(bin_size=False)
        docs = {}
        for key, title in FILES.items():
            if not rec[key]:
                raise Issue(f'Falta el documento {title}.')
            docs[key] = base64.b64decode(rec[key])
        return docs

    def _queue_update(self):
        self.ensure_one()
        self._lock_idle()
        if not self.env.user.has_group(MANAGER):
            raise AccessError('Se requiere ser responsable de Inventario.')
        for key, title in FILES.items():
            if not self[key]:
                raise UserError(f'Adjunte el documento {title}.')
        if not self.env[T].has_access('write') or not self.env[P].has_access('write'):
            raise AccessError('Se necesitan permisos de modificación de productos.')
        self._status(state='queued', started=fields.Datetime.now(), requester_id=self.env.uid,
                     summary='En espera de validación de los documentos y las conexiones.')
        self.env['ocu.job'].sudo().with_context({}).create({'config_id': self.id})

    def action_update(self):
        self._queue_update()
        self.env.ref(CRON).sudo()._trigger()
        return {'type': 'ir.actions.client', 'tag': 'reload'}

    @api.model
    def _schedule(self):
        # The existing cron calls this as the service user before taking a batch.
        now = fields.Datetime.now()
        self.flush_model(['automatic', 'state', 'next_run'])
        self.env.cr.execute('''
            SELECT id FROM ocu_config
             WHERE automatic IS TRUE AND next_run <= %s AND state NOT IN %s
             ORDER BY next_run, id FOR UPDATE SKIP LOCKED
        ''', (now, ACTIVE))
        for cfg in self.browse([row[0] for row in self.env.cr.fetchall()]):
            runner = cfg.runner_id
            try:
                with self.env.cr.savepoint():
                    if (not runner or not runner.active or runner.share
                            or cfg.company_id not in runner.company_ids):
                        raise UserError('Revise el usuario de «Ejecutar como» y su compañía.')
                    local = cfg.with_user(runner).with_context(
                        {}, allowed_company_ids=[cfg.company_id.id], bin_size=False)
                    local._queue_update()
            except (UserError, AccessError) as exc:
                detail = ('Revise los permisos de Inventario y de productos del usuario de «Ejecutar como».'
                          if isinstance(exc, AccessError) else str(exc))
                cfg._status(state='error', started=now, requester_id=runner.id,
                            summary='Actualización automática. ' + detail + ' No se han enviado cambios.')
            # Also advance after validation failures. The previous report stays available.
            cfg._status(last_auto_at=now)


class Secret(models.Model):
    _name = 'ocu.secret'
    _description = 'Credencial privada del servicio comercial'
    _log_access = False
    connection_id = fields.Many2one('ocu.connection', required=True, ondelete='cascade')
    secret = fields.Char(required=True, trim=False, copy=False)
    _sql_constraints = [('one_secret', 'unique(connection_id)', 'Ya hay una credencial.')]


class Connection(models.Model):
    _name = 'ocu.connection'
    _description = 'Conexión de información comercial'

    config_id = fields.Many2one('ocu.config', required=True, ondelete='cascade')
    company_id = fields.Many2one(related='config_id.company_id', store=True, index=True)
    name = fields.Char('Nombre', required=True)
    role = fields.Selection([('target', 'Destino adicional'),
                             ('legacy', 'Odoo 16 · Solo lectura')], required=True, default='target', string='Función')
    active = fields.Boolean(default=True)
    enabled = fields.Boolean('Habilitada', default=True)
    url = fields.Char('URL del Odoo', help='URL base. HTTP envía credenciales y datos sin cifrar.')
    db = fields.Char('Base de datos')
    login = fields.Char('Usuario técnico')
    remote_company = fields.Integer('ID de compañía remota', default=0,
        help='Cero usa la compañía principal del usuario técnico. En Odoo 16 se propone la compañía 2.')
    password = fields.Char('Password', compute='_blank', inverse='_keep', trim=False, copy=False)
    has_key = fields.Boolean('Credencial guardada', compute='_has_key')

    @api.constrains('role', 'config_id', 'active')
    def _check_single_legacy(self):
        for rec in self:
            if rec.active and rec.role == 'legacy' and self.sudo().search_count([
                    ('config_id', '=', rec.config_id.id), ('role', '=', 'legacy'),
                    ('active', '=', True), ('id', '!=', rec.id)]):
                raise ValidationError('Solo se admite una conexión a Odoo 16 por compañía. Edite la existente.')

    @api.onchange('role')
    def _onchange_role(self):
        if not self._origin.id:
            self.remote_company = 2 if self.role == 'legacy' else 0

    def _blank(self):
        for rec in self:
            rec.password = False

    def _keep(self):
        pass

    def _secret(self):
        self.ensure_one()
        return self.env['ocu.secret'].sudo().search([('connection_id', '=', self.id)], limit=1)

    def _has_key(self):
        for rec in self:
            rec.has_key = bool(rec.id and rec._secret())

    @api.model
    def _clean(self, vals):
        if not self.env.user.has_group(ADMIN):
            raise AccessError('Solo Ajustes puede gestionar las conexiones.')
        data = dict(vals)
        if 'url' in data:
            try:
                raw = (data['url'] or '').strip()
                data['url'] = endpoint(raw) if raw else False
            except Issue as exc:
                raise ValidationError(str(exc)) from None
        password = data.pop('password', False)
        return data, password

    def _save(self, password, changed=False):
        self.ensure_one()
        if self.remote_company < 0:
            raise ValidationError('Indique un ID de compañía positivo o cero.')
        secret = self._secret()
        if (changed and not password) or not self.url:
            secret.unlink()
        if password and self.url:
            if secret:
                secret.write({'secret': password})
            else:
                self.env['ocu.secret'].sudo().create({'connection_id': self.id, 'secret': password})
        self.invalidate_recordset(['password', 'has_key'])
        if self.enabled and (self.url or self.role == 'target'):
            if not (self.url and self.db and self.login and self._secret().secret):
                raise ValidationError('Complete URL, base de datos, usuario y contraseña. '
                                      'Al cambiar el servidor, base o usuario debe reintroducir la contraseña.')

    @api.model_create_multi
    def create(self, vals_list):
        pairs = [self._clean(v) for v in vals_list]
        for data, _ in pairs:
            self.env['ocu.config'].browse(data['config_id'])._lock_idle()
            if data.get('role') == 'legacy':
                data.setdefault('remote_company', 2)
        records = super().create([data for data, _ in pairs])
        for rec, (_, password) in zip(records, pairs):
            rec._save(password)
        return records

    def write(self, vals):
        data, password = self._clean(vals)
        if 'config_id' in data:
            raise UserError('La conexión pertenece a su compañía de origen.')
        self.mapped('config_id')._lock_idle()
        changed = {r.id for r in self if any(k in data and data[k] != r[k] for k in ('url', 'db', 'login'))}
        ok = super().write(data)
        for rec in self:
            rec._save(password, rec.id in changed)
        return ok

    def unlink(self):
        self.mapped('config_id')._lock_idle()
        return super().unlink()

    def _backend(self):
        self.ensure_one()
        if not self.url:
            raise Issue('Indique una URL para probar la conexión.')
        client = Client(self.url, self.db, self.login, self._secret().secret, self.remote_company)
        return Backend(client=client, legacy=self.role == 'legacy')

    def action_test(self):
        self.ensure_one()
        self.check_access('read')
        if not self.env.user.has_group(ADMIN):
            raise AccessError('Se requiere acceso a Ajustes.')
        try:
            db = self._backend()
            db.require(P, ['qty_available', 'default_code'])
            db.find(P, db.scope() + [('id', '=', 0)], ['id'])
            if self.role == 'target':
                db.require(T, BASIC + EXTRA + ['product_brand_id', 'qty_available'])
                db.require(P, [LOCAL, ES, BG])
        except Exception as exc:
            raise UserError(reason(exc)) from None
        return dict(type='ir.actions.client', tag='display_notification',
                    params=dict(type='success', message=f'Conexión correcta. Compañía ID {db.company}.'))
