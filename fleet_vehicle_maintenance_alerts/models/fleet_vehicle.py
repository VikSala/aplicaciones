from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class FleetVehicle(models.Model):
    _inherit = "fleet.vehicle"

    next_itv_date = fields.Date(
        string="Próxima I.T.V.",
        help="Fecha de la siguiente inspección. Se avisará desde 15 días antes.",
        tracking=True,
        copy=False,
    )
    oil_change_at_odometer = fields.Integer(
        string="Cambio de aceite",
        help="Kilometraje TOTAL del odómetro al que corresponderá el próximo cambio. "
             "Se avisará al superar este valor. Poner 0 para no configurar aviso.",
        tracking=True,
        copy=False,
    )
    my_alerts_enabled = fields.Boolean(
        string="Activar alertas",
        compute="_compute_my_alerts_enabled",
        inverse="_inverse_my_alerts_enabled",
        help="Esta casilla es individual por usuario. Activa los avisos emergentes "
             "de ITV y aceite de este vehículo únicamente para tu usuario.",
        copy=False,
    )

    @api.constrains("oil_change_at_odometer")
    def _check_oil_change_at_odometer(self):
        for vehicle in self:
            if vehicle.oil_change_at_odometer < 0:
                raise ValidationError(_("El kilometraje del cambio de aceite no puede ser negativo."))

    @api.depends_context("uid")
    def _compute_my_alerts_enabled(self):
        saved_ids = self.filtered(lambda vehicle: bool(vehicle.id)).ids
        enabled_vehicle_ids = set()
        if saved_ids:
            preferences = self.env["fleet.vehicle.alert.preference"].search([
                ("user_id", "=", self.env.uid),
                ("vehicle_id", "in", saved_ids),
                ("enabled", "=", True),
            ])
            enabled_vehicle_ids = set(preferences.mapped("vehicle_id").ids)
        for vehicle in self:
            vehicle.my_alerts_enabled = bool(vehicle.id and vehicle.id in enabled_vehicle_ids)

    def _inverse_my_alerts_enabled(self):
        Preference = self.env["fleet.vehicle.alert.preference"]
        for vehicle in self:
            if not vehicle.id:
                continue
            preference = Preference.search([
                ("user_id", "=", self.env.uid),
                ("vehicle_id", "=", vehicle.id),
            ], limit=1)
            if preference:
                preference.write({"enabled": bool(vehicle.my_alerts_enabled)})
            elif vehicle.my_alerts_enabled:
                Preference.create({
                    "vehicle_id": vehicle.id,
                    "user_id": self.env.uid,
                    "enabled": True,
                })
