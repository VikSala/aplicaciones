"""Planificación por empleado; el parte diario es una instantánea independiente."""
import logging

from odoo import api, fields, models, _
from odoo.exceptions import RedirectWarning, UserError

from .work_report import current_work_date, close_deadline_utc
from .settings import configured_close_time

_logger = logging.getLogger(__name__)


class WorkReportAssignment(models.Model):
    _name = 'employee.work.report.assignment'
    _description = 'Planificación de parte de trabajo'

    employee_id = fields.Many2one('hr.employee', required=True, ondelete='cascade', index=True)
    task_id = fields.Many2one('project.task', required=True, ondelete='cascade', index=True)
    start_date = fields.Date(required=True, index=True)
    _sql_constraints = [('visit_unique', 'unique(task_id, employee_id)', 'Asignación duplicada para esta tarea.')]

    @api.model
    def _serialize(self):
        self.env.cr.execute("SELECT pg_advisory_xact_lock(hashtext('optima_work_report_assignment_v1'))")
        self.env.invalidate_all()

    @api.model
    def _schedule(self, task, employees):
        plan = self.sudo()
        existing = plan.search([('task_id', '=', task.id)])
        if not task.work_report_date:
            existing.unlink()
            return
        existing.filtered(lambda row: row.employee_id not in employees).unlink()
        kept = existing.exists()
        if kept:
            kept.write({'start_date': task.work_report_date})
        for employee in (employees - kept.employee_id).sorted('id'):
            plan.create({'employee_id': employee.id, 'task_id': task.id, 'start_date': task.work_report_date})

    @api.model
    def _activate(self, tasks=None):
        today = current_work_date()
        if fields.Datetime.now() >= close_deadline_utc(today, configured_close_time(self.env)):
            return
        domain = [('start_date', '=', today), ('task_id.work_report_date', '=', today)]
        if tasks is not None:
            domain.append(('task_id', 'in', tasks.ids))
        plans = self.sudo().search(domain)
        reports = self.env['employee.work.report'].sudo()
        for task in plans.mapped('task_id').sorted('id'):
            if not task._work_report_task_eligible():
                continue
            order = task._work_report_order()
            if not order:
                continue
            eligible = task._work_report_employees(task.user_ids)
            employees = plans.filtered(lambda p: p.task_id == task).mapped('employee_id') & eligible
            if not employees:
                continue
            report = reports.search([('task_id', '=', task.id), ('work_date', '=', today)],
                                    order='id', limit=1)
            if report:
                if not (employees - report.participant_ids):
                    continue
                if not report._lock_for_edit() or not report._portal_editable():
                    continue
                participants = report.participant_ids | employees
                report.write({'participant_ids': [(6, 0, participants.ids)],
                              'report_type': 'collective' if len(participants) > 1 else 'individual',
                              'assignment_managed': True, 'revision': report.revision + 1})
            else:
                reports.create({'task_id': task.id, 'order_id': order.id, 'work_date': today,
                                'employee_id': employees[0].id, 'participant_ids': [(6, 0, employees.ids)],
                                'report_type': 'collective' if len(employees) > 1 else 'individual',
                                'assignment_managed': True, 'portal_created': True})

    @api.model
    def _cron_activate_scheduled_reports(self):
        self._serialize()
        for task in self.sudo().search([('start_date', '=', current_work_date())]).task_id.sorted('id'):
            try:
                with self.env.cr.savepoint():
                    self._activate(task)
            except Exception:
                _logger.exception('Error activando partes de tarea %s', task.id)
        self.env['employee.work.report'].sudo().search([
            ('work_date', '=', current_work_date()), ('questionnaire_completed', '=', True)
        ])._sync_daily()


class ProjectTask(models.Model):
    _inherit = 'project.task'

    work_report_date = fields.Date('Fecha de visita', index=True, copy=False,
        help='Indique el día en que los operarios deben cumplimentar el parte. Sin fecha no se programa la visita.')

    def _work_report_task_eligible(self):
        self.ensure_one()
        return bool(self.active and self.project_id and self.state not in ('1_done', '1_canceled'))

    def _work_report_order(self):
        self.ensure_one()
        task = self.sudo()
        for record in (task, task.project_id):
            for field, from_line in (('sale_line_id', True), ('sale_order_id', False)):
                if field in record._fields and record[field]:
                    order = record[field].order_id if from_line else record[field]
                    if order.state in ('sale', 'done') and (not task.company_id or order.company_id == task.company_id):
                        return order
        return self.env['sale.order']

    def _work_report_employees(self, users):
        self.ensure_one()
        if not users:
            return self.env['hr.employee'].sudo().browse()
        company = self.company_id or self.project_id.company_id or self.env.company
        employees = self.env['hr.employee'].sudo().search([
            ('user_id', 'in', users.ids), ('company_id', '=', company.id), ('active', '=', True),
        ], order='id')
        action = self.env['hr.employee.portal.action'].sudo()
        # Un usuario puede tener varias fichas de empleado. No adivinar entre ellas.
        eligible = employees.filtered(lambda e: action.employee_has_action(e, 'work_report'))
        for user in users:
            if len(eligible.filtered(lambda e: e.user_id == user)) > 1:
                raise UserError(_('El usuario %s tiene varias fichas de empleado habilitadas en esta compañía.') % user.display_name)
        return eligible

    def _work_report_removals(self, desired_users, day):
        self.ensure_one()
        removed = self.user_ids if self.work_report_date == current_work_date() and day != self.work_report_date else self.user_ids - desired_users
        if not removed:
            return self.env['employee.work.report'].sudo().browse(), self.env['hr.employee'].sudo().browse()
        return self._work_report_removals_from_users(removed)

    def _work_report_apply_removals(self, reports, employees):
        self.ensure_one()
        self.env['employee.work.report.assignment'].sudo().search([
            ('task_id', '=', self.id), ('employee_id', 'in', employees.ids),
        ]).unlink()
        for report in reports:
            remaining = report.participant_ids - employees
            if not remaining:
                report.unlink()
            else:
                report.signature_ids.filtered(lambda s: s.employee_id in employees).unlink()
                owner = report.employee_id if report.employee_id in remaining else remaining.sorted('id')[0]
                report.write({'employee_id': owner.id, 'participant_ids': [(6, 0, remaining.ids)],
                              'report_type': 'collective' if len(remaining) > 1 else 'individual',
                              'revision': report.revision + 1})

    @api.model_create_multi
    def create(self, vals_list):
        plans = self.env['employee.work.report.assignment']
        plans._serialize()
        tasks = super().create(vals_list)
        for task in tasks:
            if task.work_report_date and task._work_report_task_eligible() and task._work_report_order():
                plans._schedule(task, task._work_report_employees(task.user_ids))
        plans._activate(tasks)
        return tasks

    def write(self, vals):
        if not {'work_report_date', 'user_ids', 'sale_line_id', 'sale_order_id', 'project_id', 'active', 'state'}.intersection(vals):
            return super().write(vals)
        return self._write_work_report_assignment(vals)

    def _write_work_report_assignment(self, vals, confirmed=False):
        # Un RedirectWarning revierte incluso si otro módulo captura la excepción.
        with self.env.cr.savepoint():
            return self._write_work_report_assignment_locked(vals, confirmed)

    def _write_work_report_assignment_locked(self, vals, confirmed):
        plans = self.env['employee.work.report.assignment']
        plans._serialize()
        old = {task.id: (task.user_ids, task.work_report_date) for task in self}
        result = super().write(vals)
        for task in self.sorted('id'):
            desired = task.user_ids
            previous_users, previous_day = old[task.id]
            moved = previous_day == current_work_date() and previous_day != task.work_report_date
            removed_users = previous_users if moved else previous_users - desired
            if removed_users:
                reports, employees = task._work_report_removals_from_users(removed_users)
                edited = reports.filtered(lambda r: r._has_content())
                if edited and not confirmed:
                    if len(self) != 1:
                        raise UserError(_('Hay partes editados. Modifica las asignaciones de cada tarea individualmente.'))
                    action = self.env.ref('hr_employee_work_report.action_work_report_assignment_confirm')
                    raise RedirectWarning(
                        _('Hay partes ya editados. Al mover la visita de hoy o retirar al último operario se eliminará el borrador completo. Si quedan participantes, solo se retirarán las firmas y el acceso de quienes salgan. Los cambios del formulario aún no se han guardado.'),
                        action.id, _('Revisar y confirmar'),
                        {'default_task_id': task.id, 'default_work_report_date': fields.Date.to_string(task.work_report_date) if task.work_report_date else False, 'default_user_ids': [(6, 0, desired.ids)]})
                task._work_report_apply_removals(reports, employees)
            if task._work_report_task_eligible() and task._work_report_order():
                plans._schedule(task, task._work_report_employees(desired) if task.work_report_date else self.env['hr.employee'])
            elif 'work_report_date' in vals:
                plans.sudo().search([('task_id', '=', task.id)]).unlink()
        plans._activate(self)
        return result

    def _work_report_removals_from_users(self, removed):
        self.ensure_one()
        company = self.company_id or self.project_id.company_id or self.env.company
        employees = self.env['hr.employee'].sudo().with_context(active_test=False).search([
            ('user_id', 'in', removed.ids), ('company_id', '=', company.id),
        ])
        reports = self.env['employee.work.report'].sudo().search([
            ('task_id', '=', self.id), ('work_date', '=', current_work_date()),
            ('state', '=', 'draft'), ('participant_ids', 'in', employees.ids),
        ], order='id')
        return reports.filtered(lambda r: r._lock_for_edit() and r._portal_editable()), employees

    def action_work_report_manage_assignment(self):
        self.ensure_one()
        self.check_access('write')
        action = self.env.ref('hr_employee_work_report.action_work_report_assignment_confirm').read()[0]
        action['context'] = dict(self.env.context, default_task_id=self.id, default_work_report_date=self.work_report_date,
                                 default_user_ids=[(6, 0, self.user_ids.ids)])
        return action


class WorkReportAssignmentConfirm(models.TransientModel):
    _name = 'employee.work.report.assignment.confirm'
    _description = 'Confirmar asignación de operarios'

    task_id = fields.Many2one('project.task', required=True, readonly=True)
    user_ids = fields.Many2many('res.users', string='Personas asignadas')
    work_report_date = fields.Date('Fecha de visita')
    original_date = fields.Date(readonly=True)
    warning = fields.Text(compute='_compute_warning')
    accept_loss = fields.Boolean(string='Acepto la pérdida de información indicada')
    original_users = fields.Char(readonly=True)

    @api.model
    def default_get(self, fields_list):
        vals = super().default_get(fields_list)
        task = self.env['project.task'].browse(vals.get('task_id')).exists()
        if task:
            task.check_access('write')
            vals.setdefault('work_report_date', task.work_report_date)
            vals['original_date'] = task.work_report_date
            vals['original_users'] = ','.join(map(str, sorted(task.user_ids.ids)))
        return vals

    @api.depends('task_id', 'user_ids', 'work_report_date')
    def _compute_warning(self):
        for wizard in self:
            wizard.warning = False
            if wizard.task_id:
                wizard.task_id.check_access('write')
                reports, employees = wizard.task_id._work_report_removals(wizard.user_ids, wizard.work_report_date)
                wizard.warning = wizard._describe_loss(reports.filtered(lambda r: r._has_content()), employees)

    def _describe_loss(self, reports, employees):
        return '\n'.join('%s (%s): %s' % (r.name, r.work_date,
            _('se eliminará todo el parte, firmas y multimedia') if not (r.participant_ids - employees)
            else _('se retirará el acceso y las firmas de %s; se conservan los datos compartidos') % ', '.join((r.participant_ids & employees).mapped('name')))
            for r in reports)

    def action_confirm(self):
        self.ensure_one()
        task = self.task_id
        task.check_access('write')
        plans = self.env['employee.work.report.assignment']
        plans._serialize()
        if self.original_date != task.work_report_date or (self.original_users or '') != ','.join(map(str, sorted(task.user_ids.ids))):
            raise UserError(_('Otra persona ha cambiado la asignación. Cierre y vuelva a abrir el asistente.'))
        reports, employees = task._work_report_removals(self.user_ids, self.work_report_date)
        warning = self._describe_loss(reports.filtered(lambda r: r._has_content()), employees)
        if warning and not self.accept_loss:
            raise UserError(_('Hay información editada. Marque la casilla de aceptación para continuar:\n%s') % warning)
        task._write_work_report_assignment({'user_ids': [(6, 0, self.user_ids.ids)],
                                            'work_report_date': self.work_report_date}, confirmed=True)
        return {'type': 'ir.actions.act_window_close'}
