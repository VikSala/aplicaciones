"""La ubicación base se define en Ajustes; no se codifican nombres de almacenes."""

from odoo import api, fields, models
from odoo.exceptions import ValidationError

PARAM_BASE = "hr_employee_inventory.base_location_id"


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    portal_inventory_base_location_id = fields.Many2one(
        "stock.location", string="Ubicación base del portal Inventario",
        config_parameter=PARAM_BASE,
        domain=[("usage", "=", "internal")],
        help="Ubicación predeterminada para todas las entradas desde el portal. "
             "Las ubicaciones de cada SKU se ofrecen como alternativas.",
    )

    @api.constrains("portal_inventory_base_location_id")
    def _check_portal_inventory_base(self):
        for setting in self:
            if setting.portal_inventory_base_location_id and setting.portal_inventory_base_location_id.usage != "internal":
                raise ValidationError("La ubicación base debe ser una ubicación interna.")


class StockLocation(models.Model):
    _inherit = "stock.location"

    @api.model
    def portal_inventory_base(self):
        """Si no existe ajuste explícito, usar la ubicación principal de un único almacén.

        Nunca escoger aleatoriamente entre varios almacenes.
        """
        raw = self.env["ir.config_parameter"].sudo().get_param(PARAM_BASE)
        if raw:
            try:
                location = self.sudo().browse(int(raw)).exists()
            except (TypeError, ValueError):
                location = self.browse()
            return location if location and location.usage == "internal" else self.browse()
        warehouses = self.env["stock.warehouse"].sudo().search([], limit=2)
        if len(warehouses) == 1 and warehouses.lot_stock_id.usage == "internal":
            return warehouses.lot_stock_id
        return self.browse()
