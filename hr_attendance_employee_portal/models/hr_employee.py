from odoo import fields, models


class HrEmployee(models.Model):
    _inherit = "hr.employee"

    # Estos campos nunca se exponen a la API publica del portal.
    portal_pin_failed_attempts = fields.Integer(
        string="Intentos fallidos de PIN del portal",
        default=0,
        copy=False,
        groups="hr_attendance.group_hr_attendance_manager",
    )
    portal_pin_locked_until = fields.Datetime(
        string="PIN del portal bloqueado hasta",
        copy=False,
        groups="hr_attendance.group_hr_attendance_manager",
    )
