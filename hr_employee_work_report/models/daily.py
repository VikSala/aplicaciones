"""Parte individual diario. Los partes de visita siguen siendo el origen de las horas."""
import base64
import logging

from odoo import api, fields, models, _
from odoo.exceptions import ValidationError, UserError
from .work_report import HHMM, _optima_report_logo_data_uri

_logger = logging.getLogger(__name__)
BREAK_FIELDS = ('break_start', 'break_end', 'lunch_start', 'lunch_end')


def validate_breaks(values):
    periods = []
    for first, last in (('break_start', 'break_end'), ('lunch_start', 'lunch_end')):
        start, end = values.get(first), values.get(last)
        if not start and not end:
            continue
        if not all(isinstance(t, str) and HHMM.fullmatch(t) for t in (start, end)) or start >= end:
            raise ValidationError(_('Indica el inicio y fin de cada pausa en orden, o deja ambos vacíos.'))
        if any(start < b and end > a for a, b in periods):
            raise ValidationError(_('Las pausas no pueden solaparse.'))
        periods.append((start, end))


def visit_row(visit):
    spans = [(visit.work1_start, visit.work1_end)]
    if visit.work2_enabled:
        spans.append((visit.work2_start, visit.work2_end))
    for enabled, start, end in ((visit.travel1_enabled, visit.travel1_depart, visit.travel1_arrive),
                                (visit.travel2_enabled, visit.travel2_depart, visit.travel2_arrive)):
        if enabled:
            spans.append((start, end))
    partner = visit.order_id.partner_shipping_id or visit.task_id.partner_id or visit.customer_id
    address = ', '.join(filter(None, (partner.street, partner.street2,
                                      ' '.join(filter(None, (partner.zip, partner.city))), partner.state_id.name)))
    return dict(start=min(a for a, b in spans), end=max(b for a, b in spans),
                pv=visit.order_id.name, location=address or partner.name or visit.task_id.name,
                vehicle=visit.vehicle_name or '', task=visit.task_id.name)


def daily_data(visits, employee):
    if not visits or not all(v._daily_complete() for v in visits):
        return {}
    rows = sorted((visit_row(v) for v in visits), key=lambda r: (r['start'], r['end'], r['pv']))
    return dict(installer=employee.name, date=visits[0].work_date.strftime('%d/%m/%Y'),
                coworkers=', '.join((visits.participant_ids - employee).sorted('name').mapped('name')),
                vehicles=', '.join(dict.fromkeys(r['vehicle'] for r in rows if r['vehicle'])), rows=rows)


class Visit(models.Model):
    _inherit = 'employee.work.report'

    def _daily_complete(self):
        self.ensure_one()
        if not self.questionnaire_completed:
            return False
        try:
            self._hours_from_intervals()
        except ValidationError:
            return False
        return True

    def _daily_keys(self):
        return {(emp.id, visit.work_date) for visit in self.sudo() for emp in visit.participant_ids}

    def _sync_daily(self, previous=None):
        daily = self.env['employee.work.report.daily'].sudo()
        for employee_id, day in sorted(self._daily_keys() | (previous or set())):
            daily._refresh(self.env['hr.employee'].sudo().browse(employee_id), day)

    @api.model_create_multi
    def create(self, vals_list):
        visits = super().create(vals_list)
        visits._sync_daily()
        return visits

    def unlink(self):
        previous = self._daily_keys()
        result = super().unlink()
        self.browse()._sync_daily(previous)
        return result

    def write(self, vals):
        if not any(k.startswith(('work1_', 'work2_', 'travel1_', 'travel2_')) or
                   k in ('participant_ids', 'work_date', 'questionnaire_completed', 'vehicle_id',
                         'vehicle_name', 'order_id', 'task_id') for k in vals):
            return super().write(vals)
        previous = self._daily_keys()
        result = super().write(vals)
        self._sync_daily(previous)
        return result


class Daily(models.Model):
    _name = 'employee.work.report.daily'
    _description = 'Parte diario del instalador'
    _order = 'work_date desc, employee_id'
    _rec_name = 'employee_id'
    _sql_constraints = [('day_unique', 'unique(employee_id, work_date)', 'Ya existe este parte diario.')]

    employee_id = fields.Many2one('hr.employee', required=True, index=True, ondelete='restrict', string='Instalador')
    work_date = fields.Date(required=True, index=True, string='Fecha')
    ready = fields.Boolean(default=False, index=True, string='Completo')
    summary = fields.Json()
    break_start = fields.Char(size=5, string='Inicio almuerzo')
    break_end = fields.Char(size=5, string='Fin almuerzo')
    lunch_start = fields.Char(size=5, string='Inicio comida')
    lunch_end = fields.Char(size=5, string='Fin comida')
    pdf = fields.Binary(attachment=True, copy=False)
    pdf_pending = fields.Boolean(default=True, index=True)
    version = fields.Integer(default=1)

    @api.model
    def _find(self, employee, day):
        return self.search([('employee_id', '=', employee.id), ('work_date', '=', day)], limit=1)

    @api.model
    def _refresh(self, employee, day):
        record = self._find(employee, day)
        visits = self.env['employee.work.report'].search([
            ('participant_ids', 'in', employee.ids), ('work_date', '=', day)], order='id')
        data = daily_data(visits, employee)
        if record:
            if (record.summary or {}) != data:
                # Una jornada distinta requiere revisar de nuevo sus pausas antes de publicar.
                record.write({'summary': data, 'ready': bool(data), 'pdf': False,
                              'pdf_pending': bool(data), 'version': record.version + 1,
                              'dispatch_ids': [(5, 0, 0)], 'submitted_at': False})
        elif data:
            record = self.create({'employee_id': employee.id, 'work_date': day, 'summary': data, 'ready': True})
        return record

    def _portal_data(self):
        if not self or not self.ready:
            return False
        return dict(self.summary, id=self.id, version=self.version,
                    delivery_state=self.delivery_state, previously_sent=bool(self.channel_sent_at),
                    pauses={key: self[key] or '' for key in BREAK_FIELDS})

    def _save_breaks(self, values):
        self.ensure_one()
        if not isinstance(values, dict) or set(values) != set(BREAK_FIELDS) or not all(
                isinstance(value, str) for value in values.values()):
            raise ValidationError(_('Formato de pausas incorrecto.'))
        validate_breaks(values)
        self.write(dict(values, pdf=False, pdf_pending=True, version=self.version + 1))

    def _logo(self):
        return _optima_report_logo_data_uri()

    def _pdf_bytes(self):
        self.ensure_one()
        if not self.ready:
            raise UserError(_('Quedan visitas por completar.'))
        cached = self.with_context(bin_size=False).pdf
        if cached:
            return base64.b64decode(cached)
        content, fmt = self.env['ir.actions.report']._render_qweb_pdf(
            'hr_employee_work_report.action_daily_pdf', res_ids=self.ids)
        if not content.startswith(b'%PDF'):
            raise UserError(_('No se pudo generar el PDF diario.'))
        return content

    @api.model
    def _archive_pending(self):
        pending = self.search([('ready', '=', True), ('pdf_pending', '=', True)], limit=50, order='write_date, id')
        for record in pending:
            try:
                with self.env.cr.savepoint():
                    record.write({'pdf': base64.b64encode(record._pdf_bytes()), 'pdf_pending': False})
            except Exception:
                _logger.exception('Error generando parte diario %s', record.id)

    def action_print_daily(self):
        self.ensure_one()
        self.check_access('read')
        if not self.ready:
            raise UserError(_('Quedan visitas pendientes.'))
        return self.env.ref('hr_employee_work_report.action_daily_pdf').report_action(self)


class Task(models.Model):
    _inherit = 'project.task'

    def action_daily_reports(self):
        self.ensure_one()
        self.check_access('read')
        visits = self.employee_work_report_ids
        keys = visits._daily_keys()
        days = self.env['employee.work.report.daily'].search([
            ('employee_id', 'in', visits.participant_ids.ids),
            ('work_date', 'in', visits.mapped('work_date')),
            ('ready', '=', True),
        ]).filtered(lambda d: (d.employee_id.id, d.work_date) in keys)
        return dict(type='ir.actions.act_window', name=_('Partes diarios del instalador'),
                    res_model='employee.work.report.daily', view_mode='list', domain=[('id', 'in', days.ids)])
