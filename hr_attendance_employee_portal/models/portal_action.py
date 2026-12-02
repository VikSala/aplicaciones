"""Registro de acciones del quiosco personal, configurable por departamento.

Cada módulo funcional registra su tarjeta con un código técnico estable.
La autorización se resuelve en servidor en cada petición; no depende del JS.
"""

import re

from odoo import api, fields, models
from odoo.exceptions import ValidationError


class EmployeePortalAction(models.Model):
    _name = "hr.employee.portal.action"
    _description = "Acción del portal personal del empleado"
    _order = "sequence, id"

    name = fields.Char(string="Tarjeta", required=True, translate=True)
    code = fields.Char(string="Código técnico", required=True, index=True, copy=False)
    description = fields.Char(string="Descripción", translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    icon = fields.Selection([
        ("fa-clipboard", "Portapapeles"),
        ("fa-cubes", "Inventario"),
        ("fa-wrench", "Herramientas"),
        ("fa-tasks", "Tareas"),
        ("fa-truck", "Vehículo"),
        ("fa-folder-open", "Documentos"),
    ], string="Icono", default="fa-clipboard", required=True)
    department_ids = fields.Many2many(
        "hr.department",
        "hr_employee_portal_action_department_rel",
        "action_id",
        "department_id",
        string="Departamentos autorizados",
        help="Sin departamentos asignados, esta tarjeta no se muestra a nadie.",
    )

    _sql_constraints = [
        ("hr_employee_portal_action_code_unique", "unique(code)",
         "Cada acción del portal necesita un código técnico único."),
    ]

    @api.constrains("code")
    def _check_code(self):
        for action in self:
            if not action.code or not re.fullmatch(r"[a-z][a-z0-9_]{1,39}", action.code) or action.code == "attendance":
                raise ValidationError("Código técnico inválido o reservado del portal.")

    @api.model
    def employee_has_action(self, employee, code):
        """La acción Fichar es universal; las demás requieren departamento.

        Se consulta en cada petición para invalidar inmediatamente los permisos
        cuando el empleado cambie de departamento o se desactive la tarjeta.
        """
        if code == "attendance":
            return bool(employee and employee.exists() and employee.allow_kiosk_access)
        if not employee or not employee.exists() or not employee.allow_kiosk_access:
            return False
        department = employee.department_id
        if not department or not isinstance(code, str):
            return False
        action = self.sudo().search([("code", "=", code), ("active", "=", True)], limit=1)
        return bool(action and department.id in action.department_ids.ids)

    @api.model
    def employee_cards(self, employee):
        """Lista blanca de datos públicos renderizables desde una URL personal."""
        if not employee or not employee.exists() or not employee.allow_kiosk_access:
            return []
        department = employee.department_id
        if not department:
            return []
        actions = self.sudo().search([
            ("active", "=", True),
            ("department_ids", "in", [department.id]),
        ], order="sequence, id")
        return [{
            "code": action.code,
            "name": action.name,
            "description": action.description or "",
            "icon": action.icon or "fa-clipboard",
        } for action in actions]


class HrDepartment(models.Model):
    _inherit = "hr.department"

    portal_action_ids = fields.Many2many(
        "hr.employee.portal.action",
        "hr_employee_portal_action_department_rel",
        "department_id",
        "action_id",
        string="Tarjetas del portal",
        groups="hr.group_hr_manager",
        help="Tarjetas adicionales a Fichar, que aparece siempre para todos los empleados.",
    )
