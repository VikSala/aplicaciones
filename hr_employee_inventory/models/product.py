"""Ubicaciones adicionales por SKU (variante), no textos libres."""

from odoo import Command, api, fields, models
from odoo.exceptions import ValidationError


class ProductProduct(models.Model):
    _inherit = "product.product"

    portal_inventory_location_ids = fields.Many2many(
        "stock.location", "hr_employee_inventory_product_location_rel",
        "product_id", "location_id", string="Ubicaciones de almacén",
        domain=[("usage", "=", "internal")],
        help="Ubicaciones adicionales autorizadas para incorporar unidades de este SKU. "
             "La ubicación base configurada sigue estando disponible.",
    )

    @api.constrains("portal_inventory_location_ids")
    def _check_portal_inventory_locations(self):
        for product in self:
            if any(loc.usage != "internal" for loc in product.portal_inventory_location_ids):
                raise ValidationError("Solo puedes elegir ubicaciones internas de almacén.")


class ProductTemplate(models.Model):
    _inherit = "product.template"

    # Puente de configuración para plantillas con un solo SKU; las plantillas
    # con varias variantes se configuran en cada product.product por separado.
    portal_inventory_location_ids = fields.Many2many(
        "stock.location", string="Ubicaciones de almacén",
        compute="_compute_portal_inventory_locations",
        inverse="_inverse_portal_inventory_locations",
        domain=[("usage", "=", "internal")],
    )

    @api.depends("product_variant_ids.portal_inventory_location_ids", "product_variant_count")
    def _compute_portal_inventory_locations(self):
        for template in self:
            variants = template.product_variant_ids
            template.portal_inventory_location_ids = (
                variants.portal_inventory_location_ids if len(variants) == 1 else False
            )

    def _inverse_portal_inventory_locations(self):
        for template in self:
            variants = template.product_variant_ids
            if len(variants) != 1:
                raise ValidationError(
                    "Configura las ubicaciones desde cada variante/SKU de este producto."
                )
            variants.write({
                "portal_inventory_location_ids": [Command.set(template.portal_inventory_location_ids.ids)]
            })
