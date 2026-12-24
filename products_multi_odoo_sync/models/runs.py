import time
from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError
from ..engine import TEMPLATE, error_text, Issue
from .transfer import Transfer

MODES = [('single', 'Solo el producto abierto'),
         ('pending', 'Todos los cambios pendientes')]
STATUS = [('create', 'Alta'), ('update', 'Modificación'), ('delete', 'Eliminación'),
          ('archive', 'Archivo alternativo'), ('same', 'Sin cambios'), ('skip', 'Omitido'),
          ('error', 'Incidencia')]
CRON = 'products_multi_odoo_sync.cron_opos'


class Wizard(models.TransientModel):
    _name = 'opos.wizard'
    _description = 'Enviar productos a otros Odoos'

    template_id = fields.Many2one(TEMPLATE, string='Ficha abierta', readonly=True)
    target_ids = fields.Many2many('opos.target', string='Destinos', required=True,
        domain=lambda s: [('company_id', '=', s.env.company.id), ('enabled', '=', True)],
        default=lambda s: s.env['opos.target'].search([
            ('company_id', '=', s.env.company.id), ('enabled', '=', True)]))
    mode = fields.Selection(MODES, required=True, default='single', string='Alcance')
    include_delete = fields.Boolean('Procesar eliminaciones', default=True)

    def action_start(self):
        self.ensure_one()
        if not self.exists() or self.env.context.get('default_preview'):
            raise UserError('Vuelva a abrir el asistente para confirmar el envío.')
        user, company = self.env.user, self.env.company
        if not self.env[TEMPLATE]._opos_authorized():
            raise AccessError('Se requiere crear y modificar productos.')
        if self.mode == 'single':
            if not self.template_id:
                raise UserError('Abra la ficha del producto.')
            self.template_id.check_access('write')
        if not self.target_ids or any(t.company_id != company or not t.enabled for t in self.target_ids):
            raise UserError('Seleccione destinos habilitados de la compañía actual.')
        run = self.env['opos.run'].sudo().with_context({})._start(
            company.id, user.id, self.target_ids.ids, self.mode,
            delete=self.include_delete, pid=self.template_id.id)
        self.env.ref(CRON).sudo()._trigger()
        return dict(type='ir.actions.act_window', res_model='opos.run', res_id=run.id,
                    view_mode='form', target='current', name='Historial de sincronización')


class Run(models.Model):
    _name = 'opos.run'
    _description = 'Ejecución de sincronización'
    _order = 'id desc'
    _rec_name = 'started'

    started = fields.Datetime('Inicio', default=fields.Datetime.now, required=True)
    finished = fields.Datetime('Fin')
    company_id = fields.Many2one('res.company', required=True, index=True)
    user_id = fields.Many2one('res.users', required=True, string='Solicitante')
    # Retired operations are readable only in the history.
    mode = fields.Selection(MODES + [('full', 'Envío completo (histórico)'),
                                     ('optima', 'Tarifa de Óptima (histórico)')],
                            required=True, readonly=True, string='Alcance')
    preview = fields.Boolean('Simulación anterior', readonly=True)
    include_delete = fields.Boolean('Procesar eliminaciones')
    source_id = fields.Integer()
    automatic = fields.Boolean('Automática')
    summary = fields.Char('Resultado', readonly=True, copy=False)
    job_ids = fields.One2many('opos.job', 'run_id', string='Resumen por destino')
    line_ids = fields.One2many('opos.line', 'run_id', string='Detalle')
    state = fields.Selection([('queued', 'En cola'), ('running', 'En curso'),
        ('done', 'Completada'), ('warning', 'Con incidencias')], default='queued', string='Estado')

    def init(self):
        self.env.cr.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS opos_run_one_open_company
            ON opos_run(company_id) WHERE state IN ('queued', 'running')
        """)

    @api.model
    def _start(self, company, user, targets, mode='pending', *, delete=True,
               pid=False, automatic=False):
        if mode not in dict(MODES):
            raise UserError('Este alcance ya no está disponible.')
        if mode == 'single' and not pid:
            raise UserError('Seleccione una sola ficha para el envío individual.')
        self.env.cr.execute('SELECT pg_advisory_xact_lock(%s, %s)', (730142, company))
        if self.search_count([('company_id', '=', company), ('state', 'in', ('queued', 'running'))]):
            raise UserError('Ya hay una sincronización pendiente en esta compañía.')
        return self.create(dict(company_id=company, user_id=user, mode=mode, preview=False,
            include_delete=delete and mode == 'pending',
            source_id=pid if mode == 'single' else False, automatic=automatic,
            job_ids=[fields.Command.create({'target_id': i}) for i in targets]))

    @api.model
    def _schedule(self):
        now = fields.Datetime.now()
        for cfg in self.env['opos.config'].search([('automatic', '=', True),
                '|', ('next_run', '=', False), ('next_run', '<=', now)]):
            if not cfg.next_run or not cfg.runner_id:
                # Missing schedules must never cause an immediate send on activation.
                cfg._compute_next_run()
                continue
            if self.search_count([('company_id', '=', cfg.company_id.id),
                                  ('state', 'in', ['queued', 'running'])]):
                # Keep the due slot until the current job finishes.
                continue
            targets = cfg.target_ids.filtered('enabled')
            runner = cfg.runner_id
            problem = False
            if not runner.active or runner.share or cfg.company_id not in runner.company_ids:
                problem = 'Revise el usuario de «Ejecutar como» y su acceso a la compañía.'
            elif not targets:
                problem = 'No hay destinos habilitados.'
            # Reserve one run per due slot, even if the event queue is empty.
            run = self._start(cfg.company_id.id, runner.id, [] if problem else targets.ids,
                              mode='pending', delete=True, automatic=True)
            cfg.last_auto_at = run.started
            if problem:
                run._finish(summary=problem, warning=True)
                continue
            domain = [('target_id', 'in', targets.ids)]
            if cfg.user_ids:
                domain.append(('author_id', 'in', cfg.user_ids.ids))
            events = self.env['opos.event']
            if not events.search_count(domain, limit=1):
                # Complete locally. A quiet day does not prove a remote connection worked.
                summary = 'Sin cambios pendientes.'
                if cfg.user_ids and events.search_count(domain[:1], limit=1):
                    summary = 'Sin cambios pendientes para los autores seleccionados.'
                run.job_ids.write({'done': True})
                run._finish(summary=summary)

    @api.model
    def _cron(self):
        service = self.sudo().with_context({})
        service._schedule()
        run = service.search([('state', 'in', ('queued', 'running'))], order='id', limit=1)
        if not run:
            return
        run.state = 'running'
        job = run.job_ids.filtered(lambda j: not j.done)[:1]
        if job:
            try:
                job._batch()
            except Exception as exc:
                job._record(0, 'error', error_text(exc))
                job.done = True
        if all(j.done for j in run.job_ids):
            run._finish()
        if service.search_count([('state', 'in', ('queued', 'running'))]):
            service.env.ref(CRON)._trigger()

    def _finish(self, *, summary=None, warning=False):
        retired = self.preview or self.mode not in dict(MODES)
        bad = retired or warning or any(j.errors for j in self.job_ids)
        if not summary:
            if retired:
                summary = 'Operación retirada.'
            elif bad:
                summary = 'Revise las incidencias por destino.'
            else:
                changes = sum(j.created + j.updated + j.deleted + j.archived for j in self.job_ids)
                skipped = sum(j.skipped for j in self.job_ids)
                summary = f'Cambios aplicados: {changes}. Omitidos: {skipped}.'
        self.write({'state': 'warning' if bad else 'done', 'finished': fields.Datetime.now(),
                    'summary': summary})
        stale = self.search([('company_id', '=', self.company_id.id),
                             ('state', 'in', ['done', 'warning'])], offset=7)
        stale.unlink()
        if self.automatic and not bad and not any(j.last_id for j in self.job_ids):
            return
        message = ('Revise las incidencias en Inventario → Sincronización de productos → Historial.'
                   if bad else 'Proceso completado. Consulte el historial en Inventario.')
        if retired:
            message = 'Operación retirada. Se han omitido los lotes pendientes de esta ejecución.'
        self.env['bus.bus']._sendone(self.user_id.partner_id, 'simple_notification', {
            'title': 'Actualizar Odoos: Productos',
            'message': message, 'type': 'warning' if bad else 'success', 'sticky': bad})

    def action_retry(self):
        self.ensure_one()
        self.check_access('read')
        if self.company_id != self.env.company or not self.env[TEMPLATE]._opos_authorized():
            raise AccessError('Revise la compañía activa y sus permisos.')
        if self.preview or self.mode not in dict(MODES):
            raise UserError('Esta operación histórica ya no se puede reintentar.')
        targets = self.job_ids.filtered('errors').mapped('target_id').filtered('enabled')
        if not targets:
            raise UserError('No hay destinos habilitados con errores.')
        return dict(type='ir.actions.act_window', res_model='opos.wizard', view_mode='form',
            name='Reintentar destinos con incidencias', target='new',
            context=dict(default_mode=self.mode,
                         default_include_delete=self.include_delete,
                         default_template_id=self.source_id or False,
                         default_target_ids=[fields.Command.set(targets.ids)]))


class Job(models.Model):
    _name = 'opos.job'
    _description = 'Trabajo por destino'
    _rec_name = 'target_id'

    run_id = fields.Many2one('opos.run', required=True, ondelete='cascade', index=True)
    target_id = fields.Many2one('opos.target', required=True, ondelete='restrict', string='Destino')
    done = fields.Boolean('Finalizado')
    last_id = fields.Integer()
    created = fields.Integer('Altas')
    updated = fields.Integer('Cambios')
    deleted = fields.Integer('Eliminados')
    archived = fields.Integer('Archivados')
    skipped = fields.Integer('Omitidos')
    unchanged = fields.Integer('Iguales')
    errors = fields.Integer('Incidencias')

    def _record(self, pid, status, message, sku=False):
        key = dict(create='created', update='updated', delete='deleted', archive='archived',
                   same='unchanged', skip='skipped', error='errors')[status]
        self[key] += 1
        if status != 'same' or message:
            detail = message if len(message) <= 4000 else message[:3970] + '… (detalle recortado)'
            self.env['opos.line'].create(dict(run_id=self.run_id.id, target_id=self.target_id.id,
                                              source_id=pid, sku=sku, result=status, detail=detail))

    def _local(self):
        run = self.run_id
        if not run.user_id.active or run.company_id not in run.user_id.company_ids:
            raise AccessError('Usuario inactivo o compañía no autorizada.')
        local = self.env[TEMPLATE].with_user(run.user_id).with_context(
            {}, active_test=False, allowed_company_ids=[run.company_id.id], lang=self.target_id.language, bin_size=False)
        if not local._opos_authorized():
            raise Issue('El solicitante carece de permisos de creación y edición.')
        return local

    def _batch(self):
        run, dest = self.run_id, self.target_id
        if run.preview or run.mode not in dict(MODES):
            self._record(run.source_id, 'skip', 'Operación retirada. Se ha omitido este lote.')
            self.done = True
            return
        if not dest.enabled or dest.company_id != run.company_id:
            raise Issue('El destino ha sido desactivado o ha cambiado de compañía.')
        events = self.env['opos.event']
        local = self._local()
        authors = dest.config_id.user_ids.ids
        limit = 25
        if run.mode == 'single':
            ids = [run.source_id]
        else:
            domain = [('target_id', '=', dest.id), ('source_id', '>', self.last_id)]
            if authors:
                domain.append(('author_id', 'in', authors))
            ids = list(dict.fromkeys(events.search(domain, order='source_id, id', limit=limit)
                                     .mapped('source_id')))
        if not ids:
            self.done = True
            if not self.errors:
                dest.last_ok = fields.Datetime.now()
            return
        svc = None
        start = time.monotonic()
        for pid in ids:
            batch = events.search([('target_id', '=', dest.id), ('source_id', '=', pid)], order='id')
            deleted = any(batch.mapped('removed'))
            product = local.browse(pid).exists()
            if deleted and (product or not run.include_delete or run.mode == 'single'):
                self._record(pid, 'skip', 'Baja excluida del envío.')
            elif not deleted and not product:
                self._record(pid, 'skip', 'Ficha ausente sin baja explícita. No se toca el destino.')
                batch.unlink()
            elif authors and (batch[-1].author_id if batch else product.sudo().write_uid.id) not in authors:
                self._record(pid, 'skip', 'Último autor fuera del filtro.')
                batch[:-1].unlink()
            elif product and not product._opos_allowed(run.company_id):
                self._record(pid, 'skip', 'Producto de otra compañía.')
                batch.unlink()
            else:
                if svc is None:
                    svc = Transfer(self, local)
                svc.label = False
                try:
                    with self.env.cr.savepoint():
                        if deleted:
                            result = svc.delete(pid)
                        else:
                            product.check_access('read')
                            product.check_access('write')
                            result = svc.send(product)
                except Exception as exc:
                    result = ('error', error_text(exc))
                self._record(pid, *result, sku=svc.label)
                if result[0] != 'error':
                    batch.unlink()
                elif not batch and product:
                    events.create(dict(target_id=dest.id, source_id=pid,
                                       author_id=product.sudo().write_uid.id, removed=False))
            self.last_id = pid
            if run.mode == 'single':
                self.done = True
                if not self.errors:
                    dest.last_ok = fields.Datetime.now()
                break
            if time.monotonic() - start > 10:
                break


class Line(models.Model):
    _name = 'opos.line'
    _description = 'Resultado por producto'
    _order = 'id desc'

    run_id = fields.Many2one('opos.run', required=True, ondelete='cascade', index=True)
    target_id = fields.Many2one('opos.target', required=True, string='Destino')
    source_id = fields.Integer('ID local')
    sku = fields.Char('Referencia')
    result = fields.Selection(STATUS, string='Resultado')
    detail = fields.Text('Detalle')
