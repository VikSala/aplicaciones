"""Fijar la codificación del PDF del parte ÓPTIMA en wkhtmltopdf."""

from odoo import api, models


class IrActionsReport(models.Model):
    _inherit = "ir.actions.report"

    @api.model
    def _build_wkhtmltopdf_args(
        self, paperformat_id, landscape, specific_paperformat_args=None,
        set_viewport_size=False,
    ):
        args = super()._build_wkhtmltopdf_args(
            paperformat_id, landscape,
            specific_paperformat_args=specific_paperformat_args,
            set_viewport_size=set_viewport_size,
        )
        optima_format = self.env.ref(
            "hr_employee_work_report.paperformat_employee_work_report",
            raise_if_not_found=False,
        )
        if optima_format and paperformat_id and optima_format.id == paperformat_id.id:
            # Odoo 18 escribe el HTML intermedio como UTF-8. Indicárselo al
            # conversor evita García -> GarcÃ­a y Ubicación -> UbicaciÃ³n.
            args.extend(["--encoding", "utf-8"])
        return args
