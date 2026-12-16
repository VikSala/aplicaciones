"""Conservar el modo de edición de los borradores ya cumplimentados parcialmente."""
from odoo import api, SUPERUSER_ID
from odoo.addons.hr_employee_work_report.models.work_report import REPORT_CONTENT_FIELDS


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    for report in env["employee.work.report"].search([("state", "=", "draft")]):
        if any(report[field] for field in REPORT_CONTENT_FIELDS):
            report.write({"questionnaire_completed": True, "revision": report.revision + 1})
