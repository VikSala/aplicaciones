/** @odoo-module **/

import { registry } from "@web/core/registry";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";

const MODEL = "fleet.vehicle.alert.preference";
const POLLING_MS = 60_000;

function formatNumber(value) {
    return Number(value).toLocaleString("es-ES", { maximumFractionDigits: 2 });
}

function formatDate(isoDate) {
    const [year, month, day] = isoDate.split("-");
    return `${day}/${month}/${year}`;
}

function getDialogBody(alert) {
    const lines = [
        `Vehículo: ${alert.vehicle_name}`,
        `Matrícula: ${alert.license_plate}`,
        "",
    ];
    for (const trigger of alert.triggers) {
        if (trigger.type === "itv") {
            let detail;
            if (trigger.days_remaining < 0) {
                detail = `Vencida hace ${-trigger.days_remaining} día(s).`;
            } else if (trigger.days_remaining === 0) {
                detail = "Vence hoy.";
            } else {
                detail = `Faltan ${trigger.days_remaining} día(s).`;
            }
            lines.push(`ITV: ${formatDate(trigger.date)}. ${detail}`);
        } else if (trigger.type === "oil") {
            lines.push(
                `Cambio de aceite: superar ${formatNumber(trigger.target)} ${alert.unit}.`,
                `Último odómetro: ${formatNumber(trigger.current)} ${alert.unit}.`
            );
        }
        lines.push("");
    }
    lines.push("Apagar alerta desactivará los avisos de este vehículo solo para tu usuario.");
    return lines.join("\n");
}

export const fleetMaintenanceAlertService = {
    dependencies: ["orm", "dialog", "notification"],
    start(env, { orm, dialog, notification }) {
        const seenInSession = new Set();
        let checking = false;
        let showing = false;

        async function checkAlerts() {
            if (checking || showing) {
                return;
            }
            checking = true;
            try {
                const alerts = await orm.call(MODEL, "get_pending_alerts", []);
                const alert = alerts.find((item) => !seenInSession.has(item.signature));
                if (!alert) {
                    return;
                }
                seenInSession.add(alert.signature);
                showing = true;
                dialog.add(
                    ConfirmationDialog,
                    {
                        title: "Alerta de mantenimiento de flota",
                        body: getDialogBody(alert),
                        confirmLabel: "Apagar alerta",
                        confirmClass: "btn-danger",
                        confirm: async () => {
                            await orm.call(MODEL, "disable_my_alerts", [alert.vehicle_id]);
                            notification.add(
                                "Alertas desactivadas para este vehículo y tu usuario.",
                                { type: "success" }
                            );
                        },
                        cancelLabel: "Cerrar por ahora",
                        cancel: () => {},
                    },
                    {
                        onClose: () => {
                            showing = false;
                            // If several vehicles triggered, present each one at a time.
                            setTimeout(checkAlerts, 350);
                        },
                    }
                );
            } catch (error) {
                // A network or permission issue must not break the whole Odoo client.
                console.warn("No se pudieron consultar las alertas de flota", error);
            } finally {
                checking = false;
            }
        }

        setTimeout(checkAlerts, 2_000);
        setInterval(checkAlerts, POLLING_MS);
        return { checkAlerts };
    },
};

registry.category("services").add("fleet_vehicle_maintenance_alert_service", fleetMaintenanceAlertService);
