from odoo import api, SUPERUSER_ID
from odoo.addons.hr_employee_work_report.models.work_report import current_work_date


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    today = current_work_date()
    # Mantener los borradores y las próximas citas sin extender la recurrencia.
    plans = env['employee.work.report.assignment'].search([])
    visits = env['employee.work.report'].search([('work_date', '=', today), ('state', '=', 'draft')])
    for task in (plans.task_id | visits.task_id):
        dates = plans.filtered(lambda p: p.task_id == task and p.start_date >= today).mapped('start_date')
        day = max(dates) if dates else (today if task in visits.task_id else False)
        if day:
            env.cr.execute("UPDATE project_task SET work_report_date=%s WHERE id=%s", (day, task.id))
    env['project.task'].invalidate_model(['work_report_date'])
    visits._sync_daily()
