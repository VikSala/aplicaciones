from odoo import fields, models


class HrAttendance(models.Model):
    _inherit = 'hr.attendance'

    check_in = fields.Datetime(tracking=False)
    check_out = fields.Datetime(tracking=False)
    overtime_status = fields.Selection(tracking=False)
    validated_overtime_hours = fields.Float(tracking=False)

    def write(self, vals):
        check_in = vals.get('check_in')

        res = super().write(vals)

        if check_in:
            self.env.cr.execute(
                "UPDATE hr_attendance SET create_date = %s WHERE id IN %s",
                (check_in, tuple(self.ids)),
            )
            self.invalidate_recordset(['create_date'])

            for attendance in self:
                creation_message = self.env['mail.message'].search([
                    ('model', '=', 'hr.attendance'),
                    ('res_id', '=', attendance.id),
                ], order='date asc', limit=1)
                if creation_message:
                    creation_message.write({'date': attendance.check_in})

        return res