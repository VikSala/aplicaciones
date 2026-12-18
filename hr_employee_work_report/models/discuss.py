"""Publicación de los PDF en Conversaciones tras finalizar la jornada por PIN."""
from datetime import timedelta
import base64
import logging
import re

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError

from .daily import daily_data
from .work_report import current_work_date

_logger = logging.getLogger(__name__)
CHANNEL_ID = 1
CONTROLLED = {'channel_prepared_at', 'last_editor_id', 'channel_sent_at', 'channel_message_id', 'channel_author_id'}


class ReportDispatch(models.Model):
    """Una instantánea privada por documento. Solo el proceso de envío usa este modelo."""
    _name = 'employee.work.report.dispatch'
    _description = 'Publicación de parte en Conversaciones'
    _order = 'id'
    _rec_name = 'filename'
    _sql_constraints = [('one_visit', 'unique(visit_id)', 'La visita ya está en la cola de publicación.'),
                        ('one_document', 'CHECK ((visit_id IS NULL) <> (daily_id IS NULL))',
                         'Falta el documento de origen.')]

    visit_id = fields.Many2one('employee.work.report', ondelete='cascade', index=True)
    daily_id = fields.Many2one('employee.work.report.daily', ondelete='cascade', index=True)
    author_id = fields.Many2one('hr.employee', required=True, ondelete='restrict')
    user_id = fields.Many2one('res.users', required=True, ondelete='restrict')
    partner_id = fields.Many2one('res.partner', required=True, ondelete='restrict')
    body = fields.Char(required=True)
    filename = fields.Char(required=True)
    snapshot = fields.Binary(attachment=False, copy=False)
    state = fields.Selection([('pending', 'En cola'), ('sent', 'Publicado'), ('error', 'Error')],
                             default='pending', required=True, index=True)
    error = fields.Char()
    retry_after = fields.Datetime(index=True)
    message_id = fields.Many2one('mail.message', ondelete='set null')

    @api.model
    def _enqueue(self, document, employee, label, reference, content=None):
        user = employee.user_id
        if not user or not user.active or user.share or not user.partner_id.active:
            raise ValidationError(_('El empleado %s necesita un usuario interno activo.') % employee.name)
        if content is None:
            content = document._pdf_bytes()
        if not content or not content.startswith(b'%PDF'):
            raise ValidationError(_('El documento generado no es un PDF válido.'))
        source = 'visit_id' if document._name == 'employee.work.report' else 'daily_id'
        filename = re.sub(r'[^\w.-]+', '_', '%s_%s_%s' % (label, reference, document.work_date))
        return self.create({
            source: document.id, 'author_id': employee.id, 'user_id': user.id,
            'partner_id': user.partner_id.id, 'filename': filename + '.pdf',
            'body': '%s · %s · %s' % (label, reference, document.work_date.strftime('%d/%m/%Y')),
            'snapshot': base64.b64encode(content),
        })

    def _deliver(self):
        self.ensure_one()
        self.env.cr.execute('SELECT id FROM employee_work_report_dispatch WHERE id = %s FOR UPDATE SKIP LOCKED', (self.id,))
        if not self.env.cr.fetchone():
            return
        self.invalidate_recordset()
        if self.state == 'sent':
            return
        user = self.user_id
        if (not user.active or user.share or user.partner_id != self.partner_id
                or self.author_id.user_id != user or not self.partner_id.active):
            raise UserError(_('Ha cambiado la cuenta del autor. Revise el usuario asociado al empleado.'))
        channel = self.env['discuss.channel'].browse(CHANNEL_ID).exists()
        if not channel or channel.channel_type != 'channel' or not getattr(channel, 'active', True):
            raise UserError(_('El ID 1 de Conversaciones debe corresponder a un canal activo.'))
        channel = channel.with_user(user).with_context({}, lang=user.lang, tz=user.tz or 'Europe/Madrid')
        channel.check_access('read')
        content = base64.b64decode(self.with_context(bin_size=False).snapshot)
        if not content.startswith(b'%PDF'):
            raise UserError(_('Falta el PDF preparado para la publicación.'))
        message = channel.message_post(
            body=self.body, author_id=self.partner_id.id, message_type='comment',
            subtype_xmlid='mail.mt_comment', attachments=[(self.filename, content)],
        )
        if not message or message.author_id != self.partner_id or not message.attachment_ids:
            raise UserError(_('No se pudo verificar el autor o el adjunto del mensaje.'))
        document = self.visit_id or self.daily_id
        document.write({'channel_sent_at': fields.Datetime.now(), 'channel_message_id': message.id,
                        'channel_author_id': self.author_id.id})
        self.write({'state': 'sent', 'error': False, 'retry_after': False,
                    'message_id': message.id, 'snapshot': False})

    @api.model
    def _cron_publish_daily(self):
        now = fields.Datetime.now()
        batch = self.sudo().search([
            ('state', 'in', ('pending', 'error')),
            '|', ('retry_after', '=', False), ('retry_after', '<=', now),
        ], order='write_date, id', limit=60)
        for job in batch:
            try:
                # Mensaje, adjunto y sello se confirman juntos, sin afectar a los otros PDF.
                with self.env.cr.savepoint():
                    job._deliver()
            except Exception as exc:
                _logger.exception('Error publicando el documento %s en General', job.id)
                with self.env.cr.savepoint():
                    job.write({'state': 'error', 'error': str(exc)[:400],
                               'retry_after': now + timedelta(minutes=5)})


class VisitPublication(models.Model):
    _inherit = 'employee.work.report'

    channel_prepared_at = fields.Datetime(string='PDF preparado para General', readonly=True, copy=False)
    last_editor_id = fields.Many2one('hr.employee', string='Último editor del portal', readonly=True, copy=False)
    channel_author_id = fields.Many2one('hr.employee', string='Publicado por', readonly=True, copy=False)
    channel_sent_at = fields.Datetime(string='Publicado en General', readonly=True, copy=False)
    channel_message_id = fields.Many2one('mail.message', readonly=True, copy=False, ondelete='set null')

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su and any(CONTROLLED.intersection(vals) for vals in vals_list):
            raise AccessError(_('La autoría y el envío se registran automáticamente.'))
        return super().create(vals_list)

    def write(self, vals):
        if not self.env.su and CONTROLLED.intersection(vals):
            raise AccessError(_('La autoría y el envío se registran automáticamente.'))
        return super().write(vals)

    def _enqueue_visit(self):
        self.ensure_one()
        # _locked_visits ya ha bloqueado la visita para todos sus participantes.
        jobs = self.env['employee.work.report.dispatch'].sudo()
        existing = jobs.search([('visit_id', '=', self.id)], limit=1)
        if existing:
            return existing
        collective = self.report_type == 'collective'
        author = self.last_editor_id if collective else self.employee_id
        if not author or author not in self.participant_ids:
            raise ValidationError(_('Falta el último editor del colectivo %s. Un participante debe actualizarlo desde el portal.') % self.name)
        # La escritura fuerza el reintento de la segunda transacción concurrente en Odoo.
        self.write({'channel_prepared_at': fields.Datetime.now()})
        return jobs._enqueue(self, author, 'Parte colectivo' if collective else 'Parte individual',
                             '%s · %s' % (self.order_id.name, self.name))


class DailyPublication(models.Model):
    _inherit = 'employee.work.report.daily'

    channel_author_id = fields.Many2one('hr.employee', string='Publicado por', readonly=True, copy=False)
    channel_sent_at = fields.Datetime(string='Publicado en General', readonly=True, copy=False)
    channel_message_id = fields.Many2one('mail.message', readonly=True, copy=False, ondelete='set null')
    submitted_at = fields.Datetime(string='Finalizado el', copy=False)
    dispatch_ids = fields.Many2many('employee.work.report.dispatch', 'employee_daily_dispatch_rel',
                                    'daily_id', 'dispatch_id', copy=False)
    delivery_state = fields.Selection([
        ('draft', 'Por finalizar'), ('pending', 'En cola'), ('sent', 'Publicado'),
        ('error', 'Reintento pendiente')], compute='_compute_dispatch', compute_sudo=True,
        string='Conversaciones')
    delivery_error = fields.Char(string='Error de publicación', compute='_compute_dispatch', compute_sudo=True)

    @api.depends('dispatch_ids', 'dispatch_ids.state', 'dispatch_ids.error')
    def _compute_dispatch(self):
        for day in self:
            jobs = day.dispatch_ids
            failed = jobs.filtered(lambda j: j.state == 'error')
            day.delivery_error = failed[:1].error if failed else False
            if not jobs:
                day.delivery_state = 'draft'
            elif failed:
                day.delivery_state = 'error'
            elif all(job.state == 'sent' for job in jobs):
                day.delivery_state = 'sent'
            else:
                day.delivery_state = 'pending'

    def _locked_visits(self):
        """Orden de bloqueos igual que en el portal: primero visitas, después diario."""
        self.ensure_one()
        visits = self.env['employee.work.report'].search([
            ('participant_ids', 'in', self.employee_id.ids), ('work_date', '=', self.work_date)], order='id')
        for visit in visits:
            if not visit._lock_for_edit():
                raise ValidationError(_('Las visitas han cambiado. Actualiza la lista.'))
        self.env.cr.execute('SELECT id FROM employee_work_report_daily WHERE id = %s FOR UPDATE', (self.id,))
        self.invalidate_recordset()
        return visits

    def _finish_for_portal(self, employee, version, pauses):
        visits = self._locked_visits()
        if (self.employee_id != employee or self.work_date != current_work_date()
                or not self.ready or not visits or not all(v._portal_editable() for v in visits)):
            raise ValidationError(_('El parte diario ya no está disponible para finalizar.'))
        if self.delivery_state != 'draft':
            return
        if (type(version) is not int or version != self.version
                or daily_data(visits, employee.sudo()) != self.summary):
            raise ValidationError(_('Han cambiado las visitas. Actualiza la lista antes de finalizar.'))
        self._save_breaks(pauses)
        # Captura simultánea del autor y PDF. Otra jornada reutiliza la misma instantánea.
        jobs = self.env['employee.work.report.dispatch'].sudo()
        for visit in visits:
            jobs |= visit._enqueue_visit()
        label = 'Parte diario actualizado' if self.channel_sent_at else 'Parte diario'
        content = self._pdf_bytes()
        jobs |= jobs._enqueue(self, self.employee_id, label, self.employee_id.name, content)
        self.write({'submitted_at': fields.Datetime.now(), 'dispatch_ids': [(6, 0, jobs.ids)],
                    'pdf': base64.b64encode(content), 'pdf_pending': False})
