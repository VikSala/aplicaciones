"""Hora de cierre editable. Solo afecta a los nuevos partes."""

import re
from odoo import api, fields, models, _
from odoo.exceptions import ValidationError

CLOSING_PARAMETER = "hr_employee_work_report.close_time"
CLOSING_PATTERN = re.compile(r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")


def configured_close_time(env):
    value = env["ir.config_parameter"].sudo().get_param(CLOSING_PARAMETER, "00:00") or "00:00"
    return value if CLOSING_PATTERN.fullmatch(value) else "00:00"


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    work_report_close_time = fields.Char(
        string="Hora de cierre automático (HH:MM)",
        default="00:00", size=5,
        config_parameter=CLOSING_PARAMETER,
        help="Hora local de Madrid. 00:00 cierra al comenzar el día siguiente. "
             "Los cambios se aplican solo a los partes creados después de guardar.",
    )

    @api.constrains("work_report_close_time")
    def _check_work_report_close_time(self):
        for rec in self:
            if not CLOSING_PATTERN.fullmatch(rec.work_report_close_time or ""):
                raise ValidationError(_("La hora de cierre debe tener formato HH:MM (00:00–23:59)."))

    def set_values(self):
        for rec in self:
            if not CLOSING_PATTERN.fullmatch(rec.work_report_close_time or ""):
                raise ValidationError(_("La hora de cierre debe tener formato HH:MM (00:00–23:59)."))
        return super().set_values()
