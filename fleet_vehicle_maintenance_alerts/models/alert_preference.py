from odoo import api, fields, models, _
from odoo.exceptions import AccessError

from .maintenance_rules import get_maintenance_triggers


class FleetVehicleAlertPreference(models.Model):
    _name = "fleet.vehicle.alert.preference"
    _description = "Preferencia personal de alertas de mantenimiento de flota"
    _order = "id"

    vehicle_id = fields.Many2one("fleet.vehicle", required=True, ondelete="cascade", index=True)
    user_id = fields.Many2one("res.users", required=True, ondelete="cascade", index=True,
                              default=lambda self: self.env.user)
    enabled = fields.Boolean(string="Activar alertas", default=True, required=True)

    _sql_constraints = [
        ("user_vehicle_unique", "unique(user_id, vehicle_id)",
         "Ya existe una preferencia de alertas para este usuario y vehículo."),
    ]

    @api.model_create_multi
    def create(self, vals_list):
        # Do not allow RPC clients to opt other people into alerts.
        for vals in vals_list:
            if vals.get("user_id", self.env.uid) != self.env.uid and not self.env.su:
                raise AccessError(_("Solo puedes configurar tus propias alertas."))
        return super().create(vals_list)

    def write(self, vals):
        if "user_id" in vals and vals["user_id"] != self.env.uid and not self.env.su:
            raise AccessError(_("Solo puedes configurar tus propias alertas."))
        return super().write(vals)

    @api.model
    def get_pending_alerts(self):
        """Called by the web client. Only return vehicles this user can access.

        No cron/email is necessary: checking on client startup and periodically
        evaluates the exact current ITV date and odometer. No saved 'pending'
        records, so changing date/kilometres immediately recalculates triggers.
        """
        if not self.env.user.has_group("fleet.fleet_group_user"):
            return []

        preferences = self.search([
            ("user_id", "=", self.env.uid),
            ("enabled", "=", True),
            ("vehicle_id", "!=", False),
        ])
        if not preferences:
            return []

        # Ordinary search applies Odoo fleet ACLs, company rules and record rules.
        # Do not use sudo: users must not learn about inaccessible vehicles.
        vehicles = self.env["fleet.vehicle"].search([
            ("id", "in", preferences.mapped("vehicle_id").ids),
            ("active", "=", True),
        ])
        today = fields.Date.context_today(self)
        result = []
        for vehicle in vehicles:
            triggers = get_maintenance_triggers(
                today, vehicle.next_itv_date, vehicle.oil_change_at_odometer, vehicle.odometer,
            )
            if not triggers:
                continue
            result.append({
                "vehicle_id": vehicle.id,
                "vehicle_name": vehicle.model_id.display_name or vehicle.name or _("Vehículo"),
                "license_plate": vehicle.license_plate or _("Sin matrícula"),
                "unit": "mi" if vehicle.odometer_unit == "miles" else "km",
                "triggers": triggers,
                # Stable across polling; changes when a configured target changes.
                "signature": "%s:%s:%s" % (
                    vehicle.id,
                    vehicle.next_itv_date.isoformat() if vehicle.next_itv_date else "-",
                    vehicle.oil_change_at_odometer,
                ) + ":" + ",".join(trigger["type"] for trigger in triggers),
            })
        return result

    @api.model
    def disable_my_alerts(self, vehicle_id):
        """Disable this vehicle's alerts for the authenticated user only."""
        if not self.env.user.has_group("fleet.fleet_group_user"):
            raise AccessError(_("No tienes permiso para gestionar alertas de flota."))

        vehicle = self.env["fleet.vehicle"].search([("id", "=", int(vehicle_id))], limit=1)
        if not vehicle:
            raise AccessError(_("No puedes acceder a este vehículo."))

        preference = self.search([
            ("user_id", "=", self.env.uid),
            ("vehicle_id", "=", vehicle.id),
        ], limit=1)
        if preference:
            preference.write({"enabled": False})
        return True
