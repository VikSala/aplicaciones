"""Operación indivisible de suma de stock, con movimientos y auditoría.

No se escribe stock.quant.quantity manualmente: se generan stock.move de
ajuste desde la ubicación virtual de inventario hacia la ubicación física.
"""

from collections import defaultdict
import math

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools.float_utils import float_compare

MAX_LINES = 50


class EmployeeInventoryOperation(models.Model):
    _name = "hr.employee.inventory.operation"
    _description = "Incorporación de existencias desde el portal"
    _order = "id desc"

    name = fields.Char(default="Nuevo", required=True, readonly=True, copy=False)
    employee_id = fields.Many2one("hr.employee", required=True, readonly=True, ondelete="restrict", index=True)
    state = fields.Selection([
        ("draft", "Borrador"), ("done", "Confirmado"), ("cancel", "Cancelado"),
    ], required=True, default="draft", readonly=True, index=True)
    line_ids = fields.One2many("hr.employee.inventory.operation.line", "operation_id", readonly=True)
    stock_move_ids = fields.Many2many(
        "stock.move", "hr_employee_inventory_operation_stock_move_rel",
        "operation_id", "move_id", readonly=True, string="Movimientos de inventario",
    )
    completed_at = fields.Datetime(readonly=True)
    company_id = fields.Many2one("res.company", default=lambda self: self.env.company, required=True)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get("name") or vals["name"] == "Nuevo":
                vals["name"] = self.env["ir.sequence"].next_by_code(
                    "hr.employee.inventory.operation"
                ) or "Nuevo"
        return super().create(vals_list)

    def action_cancel_portal(self):
        self.ensure_one()
        self.env.cr.execute(
            "SELECT id FROM hr_employee_inventory_operation WHERE id = %s FOR UPDATE", [self.id]
        )
        self.invalidate_recordset(["state"])
        if self.state == "draft":
            self.write({"state": "cancel"})

    def _normalized_lines(self, requested_lines, base_location):
        if not isinstance(requested_lines, list) or not 1 <= len(requested_lines) <= MAX_LINES:
            raise ValidationError("Añade entre 1 y 50 productos antes de confirmar.")
        aggregated = defaultdict(float)
        products = self.env["product.product"].sudo()
        locations = self.env["stock.location"].sudo()
        for item in requested_lines:
            if not isinstance(item, dict):
                raise ValidationError("Una de las líneas no es válida.")
            try:
                pid = int(item.get("product_id"))
                lid = int(item.get("location_id"))
                quantity = float(item.get("quantity"))
            except (TypeError, ValueError, OverflowError):
                raise ValidationError("Comprueba los productos, ubicaciones y cantidades.")
            if not math.isfinite(quantity) or quantity <= 0 or quantity > 1000000:
                raise ValidationError("Las unidades deben ser mayores que cero y finitas.")
            product = products.browse(pid).exists()
            location = locations.browse(lid).exists()
            if not product or not product.active or not product.default_code or not product.is_storable:
                raise ValidationError("El SKU seleccionado no es un producto almacenable activo.")
            if product.company_id and product.company_id != self.company_id:
                raise ValidationError("El SKU pertenece a otra compañía.")
            if product.tracking != "none":
                raise ValidationError(
                    "El producto %s requiere lote o número de serie; todavía no está admitido en este formulario."
                    % product.display_name
                )
            if not location or location.usage != "internal":
                raise ValidationError("La ubicación de almacén ya no es válida.")
            if location.company_id and location.company_id != self.company_id:
                raise ValidationError("La ubicación pertenece a otra compañía.")
            if location != base_location and location.id not in product.portal_inventory_location_ids.ids:
                raise ValidationError("Esta ubicación no está autorizada para el SKU %s." % product.default_code)
            if float_compare(quantity, 0, precision_rounding=product.uom_id.rounding) <= 0:
                raise ValidationError("La cantidad debe ser compatible con la unidad de medida del producto.")
            rounded = product.uom_id.rounding
            if abs(quantity / rounded - round(quantity / rounded)) > 1e-7:
                raise ValidationError("La cantidad no es múltiplo de la precisión del producto.")
            aggregated[(pid, lid)] += quantity
        result = []
        for (pid, lid), quantity in aggregated.items():
            product = products.browse(pid)
            if float_compare(quantity, 1000000, precision_rounding=product.uom_id.rounding) > 0:
                raise ValidationError("Se ha superado el máximo de unidades por producto.")
            result.append((product, locations.browse(lid), quantity))
        return result

    def action_apply_portal(self, employee, lines):
        self.ensure_one()
        # Bloqueo SQL: dos toques o peticiones simultáneas solo producen una ejecución.
        self.env.cr.execute(
            "SELECT id FROM hr_employee_inventory_operation WHERE id = %s FOR UPDATE", [self.id]
        )
        self.invalidate_recordset(["state", "stock_move_ids"])
        if self.state == "done":
            return {"name": self.name, "already_done": True,
                    "lines": len(self.line_ids)}
        if self.state != "draft" or self.employee_id.id != employee.id:
            raise UserError("La operación no existe, está cancelada o no te pertenece.")

        base = self.env["stock.location"].portal_inventory_base()
        if not base:
            raise UserError("Configura primero la ubicación base del inventario en Ajustes de Odoo.")
        normalized = self._normalized_lines(lines, base)
        self.line_ids.unlink()
        moves = self.env["stock.move"].sudo()
        for product, location, quantity in normalized:
            inv_location = product.with_company(self.company_id).property_stock_inventory
            if not inv_location or inv_location.usage != "inventory":
                raise UserError("Falta la ubicación virtual de ajustes de inventario del producto.")
            move_vals = {
                "name": "Incorporación portal %s · %s" % (self.name, employee.name),
                "origin": self.name,
                "product_id": product.id,
                "product_uom": product.uom_id.id,
                "product_uom_qty": quantity,
                "company_id": self.company_id.id,
                "state": "confirmed",
                "location_id": inv_location.id,
                "location_dest_id": location.id,
                "is_inventory": True,
                "picked": True,
                "move_line_ids": [(0, 0, {
                    "product_id": product.id,
                    "product_uom_id": product.uom_id.id,
                    "quantity": quantity,
                    "location_id": inv_location.id,
                    "location_dest_id": location.id,
                    "company_id": self.company_id.id,
                })],
            }
            move = self.env["stock.move"].sudo().with_company(self.company_id).create(move_vals)
            moves |= move
            self.env["hr.employee.inventory.operation.line"].sudo().create({
                "operation_id": self.id, "product_id": product.id,
                "location_id": location.id, "quantity": quantity,
                "stock_move_id": move.id,
            })
        moves.with_company(self.company_id)._action_done()
        if any(move.state != "done" for move in moves):
            raise UserError("La operación no se ha completado; no se modificó el inventario.")
        self.write({
            "state": "done", "completed_at": fields.Datetime.now(),
            "stock_move_ids": [(6, 0, moves.ids)],
        })
        return {"name": self.name, "already_done": False,
                "lines": len(normalized)}


class EmployeeInventoryOperationLine(models.Model):
    _name = "hr.employee.inventory.operation.line"
    _description = "Línea de incorporación desde el portal"
    _order = "id"

    operation_id = fields.Many2one(
        "hr.employee.inventory.operation", required=True, index=True,
        ondelete="cascade", readonly=True
    )
    product_id = fields.Many2one("product.product", required=True, readonly=True)
    location_id = fields.Many2one("stock.location", required=True, readonly=True)
    quantity = fields.Float(required=True, readonly=True, digits="Product Unit of Measure")
    stock_move_id = fields.Many2one("stock.move", readonly=True)
