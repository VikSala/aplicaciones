"""Configuración inicial de la tarjeta 'Parte de trabajo'."""

import unicodedata
from odoo import api, models


def _normalize_department(name):
    normalized = unicodedata.normalize("NFKD", name or "")
    return "".join(letter for letter in normalized if not unicodedata.combining(letter)).strip().casefold()


class EmployeePortalAction(models.Model):
    _inherit = "hr.employee.portal.action"

    @api.model
    def initialize_work_report_department(self):
        """Asigna una única vez la tarjeta a Técnico (si existe).

        Nunca restablece permisos editados por un administrador en actualizaciones
        posteriores. Si no se encuentra el departamento, la tarjeta queda oculta
        hasta configurarla en Empleados > Departamentos.
        """
        parameter = self.env["ir.config_parameter"].sudo()
        key = "hr_employee_work_report.portal_department_initialized"
        card = self.env.ref("hr_employee_work_report.portal_action_work_report", raise_if_not_found=False)
        if not card:
            return
        if card.description == "Crear o editar partes":
            card.sudo().write({"description": "Consultar y editar partes asignados"})
        if parameter.get_param(key) == "1":
            return
        if not card.department_ids:
            departments = self.env["hr.department"].sudo().search([])
            matches = departments.filtered(lambda dep: _normalize_department(dep.name) == "tecnico")
            if matches:
                card.sudo().write({"department_ids": [(6, 0, matches.ids)]})
        parameter.set_param(key, "1")
