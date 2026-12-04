from odoo import fields, models


class HrAttendance(models.Model):
    _inherit = 'hr.attendance'

    check_in = fields.Datetime(tracking=False)
    check_out = fields.Datetime(tracking=False)
    overtime_status = fields.Selection(tracking=False)
    validated_overtime_hours = fields.Float(tracking=False)
