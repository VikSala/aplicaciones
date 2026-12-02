"""RPC públicos del inventario: solo sesión PIN autorizada para tarjeta inventory."""

from odoo import http
from odoo.exceptions import UserError, ValidationError
from odoo.http import request
from odoo.addons.hr_attendance_employee_portal.controllers.main import authorized_employee


class EmployeeInventoryController(http.Controller):

    def _identity(self):
        employee = authorized_employee(action="inventory")
        if not employee or not request.env["hr.employee.portal.action"].sudo().employee_has_action(
            employee, "inventory"
        ):
            return None
        return employee

    def _failure(self, exc):
        return {"ok": False, "message": str(exc)}

    def _get_operation(self, employee, operation_id):
        try:
            op_id = int(operation_id)
        except (ValueError, TypeError):
            return request.env["hr.employee.inventory.operation"].sudo().browse()
        return request.env["hr.employee.inventory.operation"].sudo().search([
            ("id", "=", op_id), ("employee_id", "=", employee.id),
        ], limit=1)

    @http.route("/hr_employee_portal/inventory/open", auth="public", type="json")
    def inventory_open(self):
        employee = self._identity()
        if not employee:
            return {"ok": False, "code": "unauthorized", "message": "Acceso no autorizado. Introduce de nuevo tu PIN."}
        base = request.env["stock.location"].sudo().portal_inventory_base()
        if not base:
            return {"ok": False, "message": "El administrador debe configurar la ubicación base del inventario en Ajustes."}
        operation = request.env["hr.employee.inventory.operation"].sudo().create({
            "employee_id": employee.id,
        })
        return {
            "ok": True,
            "operation_id": operation.id,
            "base_location": {"id": base.id, "name": base.complete_name},
        }

    @http.route("/hr_employee_portal/inventory/search", auth="public", type="json")
    def inventory_search(self, query=None):
        if not self._identity():
            return {"ok": False, "code": "unauthorized", "message": "Acceso no autorizado."}
        if not isinstance(query, str) or not 1 <= len(query.strip()) <= 80:
            return {"ok": False, "message": "Introduce un SKU válido."}
        base = request.env["stock.location"].sudo().portal_inventory_base()
        if not base:
            return {"ok": False, "message": "Configura primero la ubicación base del inventario."}
        text = query.strip()
        products = request.env["product.product"].sudo().search([
            ("default_code", "ilike", text),
            ("default_code", "!=", False),
            ("active", "=", True),
            ("is_storable", "=", True),
        ], limit=20)
        # Priorizar coincidencia exacta de SKU, sin buscar por nombre.
        products = products.sorted(key=lambda p: (
            (p.default_code or "").casefold() != text.casefold(),
            (p.default_code or "").casefold(), p.id,
        ))
        return {
            "ok": True,
            "products": [self._format_product(p, base) for p in products],
        }

    @staticmethod
    def _format_product(product, base):
        valid_locations = product.portal_inventory_location_ids.filtered(
            lambda loc: loc.usage == "internal" and loc.id != base.id
        )
        return {
            "id": product.id,
            "sku": product.default_code or "",
            "name": product.display_name,
            "uom": product.uom_id.name,
            "rounding": product.uom_id.rounding,
            "tracking": product.tracking,
            "locations": [{"id": base.id, "name": base.complete_name, "is_base": True}] + [
                {"id": loc.id, "name": loc.complete_name, "is_base": False}
                for loc in valid_locations.sorted("complete_name")
            ],
        }

    @http.route("/hr_employee_portal/inventory/confirm", auth="public", type="json")
    def inventory_confirm(self, operation_id=None, lines=None):
        employee = self._identity()
        if not employee:
            return {"ok": False, "code": "unauthorized", "message": "Acceso no autorizado. Introduce de nuevo tu PIN."}
        op = self._get_operation(employee, operation_id)
        if not op:
            return {"ok": False, "message": "La operación ya no está disponible."}
        try:
            # Guardar todo o nada. Capturamos el error fuera del savepoint para
            # no confirmar movimientos parciales si una línea falla.
            with request.env.cr.savepoint():
                result = op.action_apply_portal(employee, lines)
            return {"ok": True, **result}
        except (UserError, ValidationError) as exc:
            return self._failure(exc)

    @http.route("/hr_employee_portal/inventory/cancel", auth="public", type="json")
    def inventory_cancel(self, operation_id=None):
        employee = self._identity()
        if not employee:
            return {"ok": False, "code": "unauthorized", "message": "Acceso no autorizado."}
        op = self._get_operation(employee, operation_id)
        if op:
            op.action_cancel_portal()
        return {"ok": True}
