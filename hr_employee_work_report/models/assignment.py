"""Planificación por empleado; el parte diario es una instantánea independiente."""
import logging
from datetime import timedelta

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
    start_date = fields.Date(required=True)
    _sql_constraints = [('employee_unique', 'unique(employee_id)', 'Solo una planificación vigente por operario.')]

    @api.model
    def _serialize(self):
        self.env.cr.execute("SELECT pg_advisory_xact_lock(hashtext('optima_work_report_assignment_v1'))")
        self.env.invalidate_all()

    @api.model
    def _today_report(self, employee):
        return self.env['employee.work.report'].sudo().search([
            ('participant_ids', 'in', employee.ids), ('work_date', '=', current_work_date()),
        ], order='id desc', limit=1)

    @api.model
    def _schedule(self, task, employees):
        plan = self.sudo()
        today = current_work_date()
        for employee in employees.sorted('id'):
            current = self._today_report(employee)
            start = today
            if (current and (current.task_id != task or not current._portal_editable())
                    or fields.Datetime.now() >= close_deadline_utc(today, configured_close_time(self.env))):
                start += timedelta(days=1)
            existing = plan.search([('employee_id', '=', employee.id)], limit=1)
            vals = {'task_id': task.id, 'start_date': start}
            if existing:
                existing.write(vals)
            else:
                plan.create(dict(vals, employee_id=employee.id))

    @api.model
    def _activate(self, tasks=None):
        today = current_work_date()
        if fields.Datetime.now() >= close_deadline_utc(today, configured_close_time(self.env)):
            return
        domain = [('start_date', '<=', today)]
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
            employees = employees.filtered(lambda emp: not self._today_report(emp))
            if not employees:
                continue
            # No duplicar partes existentes del mismo trabajo; reutilizar el borrador.
            report = reports.search([('task_id', '=', task.id), ('work_date', '=', today),
                                     ('state', '=', 'draft')], order='id', limit=1)
            if report and report._lock_for_edit() and report._portal_editable():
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
        self._bootstrap_existing_assignments()
        for task in self.sudo().search([]).mapped('task_id').sorted('id'):
            try:
                with self.env.cr.savepoint():
                    self._activate(task)
            except Exception:
                _logger.exception('Error activando partes de tarea %s', task.id)


    @api.model
    def _bootstrap_existing_assignments(self):
        """Una sola vez al actualizar: nunca adivinar entre tareas ambiguas."""
        params = self.env['ir.config_parameter'].sudo()
        key = 'hr_employee_work_report.assignment_bootstrap_v1'
        if params.get_param(key):
            return
        tasks = self.env['project.task'].sudo().search([
            ('active', '=', True), ('project_id', '!=', False), ('user_ids', '!=', False),
            ('state', 'not in', ['1_done', '1_canceled']),
        ])
        candidates = {}
        existing_ids = set(self.sudo().search([]).mapped('employee_id').ids)
        for task in tasks:
            if not task._work_report_order():
                continue
            try:
                employees = task._work_report_employees(task.user_ids)
            except UserError:
                _logger.warning('Asignación ambigua de empleados en tarea %s; revisar manualmente.', task.id)
                continue
            for employee in employees:
                if employee.id not in existing_ids:
                    candidates.setdefault(employee.id, []).append(task)
        for employee_id, possible in candidates.items():
            employee = self.env['hr.employee'].sudo().browse(employee_id)
            current = self._today_report(employee)
            task = next((t for t in possible if current and current.task_id == t), None)
            if task is None and len(possible) == 1:
                task = possible[0]
            if task is not None:
                self._schedule(task, employee)
            else:
                _logger.warning('Operario %s con varias tareas previas: gestionar asignación manualmente.', employee_id)
        params.set_param(key, '1')


class ProjectTask(models.Model):
    _inherit = 'project.task'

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

    def _work_report_removals(self, desired_users):
        self.ensure_one()
        removed = self.user_ids - desired_users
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
            if task._work_report_task_eligible() and task._work_report_order():
                plans._schedule(task, task._work_report_employees(task.user_ids))
        plans._activate(tasks)
        return tasks

    def write(self, vals):
        if not {'user_ids', 'sale_line_id', 'sale_order_id', 'project_id', 'active', 'state'}.intersection(vals):
            return super().write(vals)
        return self._write_work_report_assignment(vals)

    def _write_work_report_assignment(self, vals, confirmed=False):
        # Un RedirectWarning revierte incluso si otro módulo captura la excepción.
        with self.env.cr.savepoint():
            return self._write_work_report_assignment_locked(vals, confirmed)

    def _write_work_report_assignment_locked(self, vals, confirmed):
        plans = self.env['employee.work.report.assignment']
        plans._serialize()
        old = {task.id: task.user_ids for task in self}
        previously_eligible = {task.id: bool(task._work_report_task_eligible() and task._work_report_order()) for task in self}
        result = super().write(vals)
        for task in self.sorted('id'):
            desired = task.user_ids
            # La comprobación necesita los asignados ANTERIORES al write.
            removed_users = old[task.id] - desired
            if removed_users:
                reports, employees = task._work_report_removals_from_users(removed_users)
                edited = reports.filtered(lambda r: r._has_content())
                if edited and not confirmed:
                    if len(self) != 1:
                        raise UserError(_('Hay partes editados. Modifica las asignaciones de cada tarea individualmente.'))
                    action = self.env.ref('hr_employee_work_report.action_work_report_assignment_confirm')
                    raise RedirectWarning(
                        _('Hay partes ya editados. Si continúa, se perderá el parte individual o las firmas de los operarios retirados del colectivo. Los datos compartidos del colectivo se conservan. Los cambios del formulario aún no se han guardado.'),
                        action.id, _('Revisar y confirmar'),
                        {'default_task_id': task.id, 'default_user_ids': [(6, 0, desired.ids)]})
                task._work_report_apply_removals(reports, employees)
            if task._work_report_task_eligible() and task._work_report_order():
                candidates = desired if not previously_eligible[task.id] else desired - old[task.id]
                plans._schedule(task, task._work_report_employees(candidates))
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
        action['context'] = dict(self.env.context, default_task_id=self.id,
                                 default_user_ids=[(6, 0, self.user_ids.ids)])
        return action


class WorkReportAssignmentConfirm(models.TransientModel):
    _name = 'employee.work.report.assignment.confirm'
    _description = 'Confirmar asignación de operarios'

    task_id = fields.Many2one('project.task', required=True, readonly=True)
    user_ids = fields.Many2many('res.users', string='Personas asignadas')
    warning = fields.Text(compute='_compute_warning')
    accept_loss = fields.Boolean(string='Acepto la pérdida de información indicada')
    original_users = fields.Char(readonly=True)

    @api.model
    def default_get(self, fields_list):
        vals = super().default_get(fields_list)
        task = self.env['project.task'].browse(vals.get('task_id')).exists()
        if task:
            task.check_access('write')
            vals['original_users'] = ','.join(map(str, sorted(task.user_ids.ids)))
        return vals

    @api.depends('task_id', 'user_ids')
    def _compute_warning(self):
        for wizard in self:
            if not wizard.task_id:
                wizard.warning = False
                continue
            wizard.task_id.check_access('write')
            removed = wizard.task_id.user_ids - wizard.user_ids
            employees = wizard.task_id.env['hr.employee'].sudo().with_context(active_test=False).search([
                ('user_id', 'in', removed.ids),
                ('company_id', '=', (wizard.task_id.company_id or wizard.task_id.project_id.company_id or wizard.env.company).id),
            ])
            reports = wizard.env['employee.work.report'].sudo().search([
                ('task_id', '=', wizard.task_id.id), ('work_date', '=', current_work_date()),
                ('state', '=', 'draft'), ('participant_ids', 'in', employees.ids),
            ]).filtered(lambda r: r._portal_editable() and r._has_content())
            wizard.warning = wizard._describe_loss(reports, employees)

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
        if (self.original_users or '') != ','.join(map(str, sorted(task.user_ids.ids))):
            raise UserError(_('Otra persona ha cambiado la asignación. Cierre y vuelva a abrir el asistente.'))
        reports, employees = task._work_report_removals(self.user_ids)
        warning = self._describe_loss(reports.filtered(lambda r: r._has_content()), employees)
        if warning and not self.accept_loss:
            raise UserError(_('Hay información editada. Marque la casilla de aceptación para continuar:\n%s') % warning)
        task._write_work_report_assignment({'user_ids': [(6, 0, self.user_ids.ids)]}, confirmed=True)
        # También permite inicializar asignaciones preexistentes sin reescribirlas.
        if task._work_report_task_eligible() and task._work_report_order():
            eligible = task._work_report_employees(task.user_ids)
            existing = plans.sudo().search([('employee_id', 'in', eligible.ids)])
            plans._schedule(task, eligible - existing.mapped('employee_id'))
            plans._activate(task)
        return {'type': 'ir.actions.act_window_close'}
