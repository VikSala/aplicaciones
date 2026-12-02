/** @odoo-module **/

import { onWillStart, useState } from "@odoo/owl";
import { patch } from "@web/core/utils/patch";
import { rpc } from "@web/core/network/rpc";
import attendanceApp from "@hr_attendance/public_kiosk/public_kiosk_app";

// En una URL personal validada se abre directamente el portal al iniciar.
// En el quiosco general se conserva el comportamiento original de Odoo.
patch(attendanceApp.kioskAttendanceApp.prototype, {
    setup() {
        super.setup(...arguments);
        this.portalState = useState({
            pin: "", loading: false, error: "", menuError: "",
            employeeName: "", cards: [], action: "", authenticated: false,
        });
        this.portalEmployeeId = null;
        // El logo del portal se decide antes del primer render; el quiosco
        // general y la imagen corporativa de documentos permanecen intactos.
        onWillStart(async () => {
            try {
                const branding = await rpc("/hr_employee_portal/branding", {
                    token: this.props.token,
                });
                if (branding?.is_personal && branding.employee_id && branding.employee_name) {
                    // onWillStart se ejecuta antes del primer render: el empleado
                    // llega al menu sin pasar por la pantalla de seleccion.
                    this.portalEmployeeId = branding.employee_id;
                    this.portalState.employeeName = branding.employee_name;
                    this.portalState.cards = branding.cards || [];
                    this.companyImageUrl =
                        "/hr_attendance_employee_portal/static/src/img/optima_portal.png";
                    this.switchDisplay("portal_menu");
                    await this.portalRefreshSession();
                }
            } catch (_error) {
                // Si falla la consulta se conserva el logo original de Odoo.
            }
        });
    },

    async kioskConfirm(employeeId) {
        try {
            const info = await rpc("/hr_employee_portal/identity", {
                token: this.props.token,
                employee_id: employeeId,
            });
            if (info && info.is_personal) {
                this.portalEmployeeId = employeeId;
                // Logo exclusivo de los accesos personales; el logo de la
                // empresa para documentos y quioscos generales no cambia.
                this.companyImageUrl =
                    "/hr_attendance_employee_portal/static/src/img/optima_portal.png";
                this.portalState.employeeName = info.employee_name || "";
                this.portalState.cards = info.cards || [];
                this.portalState.authenticated = false;
                this.switchDisplay("portal_menu");
                await this.portalRefreshSession();
                return;
            }
        } catch (_error) {
            this.displayNotification("No se pudo comprobar el acceso personal. Inténtalo de nuevo.");
            return;
        }
        return super.kioskConfirm(employeeId);
    },

    switchDisplay(screen) {
        if (screen.startsWith("portal_") || screen.startsWith("reports_")) {
            this.state.active_display = screen;
        } else {
            return super.switchDisplay(screen);
        }
    },

    kioskReturn() {
        const screen = this.state.active_display;
        if (screen === "portal_menu") {
            this.switchDisplay("manual");
        } else if (screen === "portal_pin") {
            this.portalState.pin = "";
            this.switchDisplay("portal_menu");
        } else if (screen === "reports_home") {
            this.switchDisplay("portal_menu");
        } else if (screen === "reports_preview") {
            this.switchDisplay("reports_edit");
        } else if (screen.startsWith("reports_")) {
            this.switchDisplay("reports_home");
        } else if (this.portalEmployeeId && (screen === "pin" || screen === "greet")) {
            // Volver desde el PIN/fichaje mantiene el nuevo flujo de portal.
            this.switchDisplay("portal_menu");
        } else {
            super.kioskReturn(...arguments);
        }
    },

    async portalAttend() {
        // Nunca autenticamos el PIN del portal fichando accidentalmente.
        // Esta es la ruta ORIGINAL del quiosco, solo cuando se pulsa «Fichar».
        return super.kioskConfirm(this.portalEmployeeId);
    },

    async portalRefreshSession(action = null) {
        if (!this.portalEmployeeId) return { ok: false, code: "pin_required" };
        const status = await rpc("/hr_employee_portal/session_status", {
            token: this.props.token,
            employee_id: this.portalEmployeeId,
            action,
        });
        if (status?.ok) {
            this.portalState.authenticated = true;
        } else if (status?.code === "pin_required") {
            this.portalState.authenticated = false;
        }
        return status;
    },

    async portalChooseAction(code) {
        // El PIN se valida una vez por empleado, pero el servidor decide en
        // cada cambio de tarjeta si la sesión sigue vigente y hay permisos.
        if (this.portalState.loading ||
            !this.portalState.cards.some((card) => card.code === code)) return;
        this.portalState.action = code;
        this.portalState.pin = "";
        this.portalState.error = "";
        this.portalState.menuError = "";
        this.portalState.loading = true;
        try {
            const status = await this.portalRefreshSession(code);
            if (status?.ok) {
                const launched = await this.portalLaunchAction(code);
                if (!launched) {
                    this.portalState.menuError = "Esta función todavía no está disponible.";
                }
            } else if (status?.code === "forbidden") {
                this.portalState.menuError = status.message || "No tienes acceso a esta función.";
            } else {
                this.switchDisplay("portal_pin");
            }
        } catch (_error) {
            this.portalState.menuError = "No hay conexión. Inténtalo de nuevo.";
        } finally {
            this.portalState.loading = false;
        }
    },

    async portalLogout() {
        if (this.portalState.loading) return;
        this.portalState.loading = true;
        this.portalState.menuError = "";
        try {
            const result = await rpc("/hr_employee_portal/logout", {});
            if (!result?.ok) throw new Error("logout failed");
            this.portalState.authenticated = false;
            this.portalState.pin = "";
            this.portalState.action = "";
        } catch (_error) {
            this.portalState.menuError = "No se pudo cerrar la sesión. Inténtalo de nuevo.";
        } finally {
            this.portalState.loading = false;
        }
    },

    async portalLaunchAction(code) {
        // Otros addons pueden ampliar este método para acciones futuras.
        if (code === "work_report" && typeof this.portalOpenReports === "function") {
            await this.portalOpenReports();
            return true;
        }
        return false;
    },

    async portalPinSubmit() {
        if (this.portalState.loading) {
            return;
        }
        this.portalState.loading = true;
        this.portalState.error = "";
        try {
            const result = await rpc("/hr_employee_portal/authenticate", {
                token: this.props.token,
                employee_id: this.portalEmployeeId,
                pin: this.portalState.pin,
                action: this.portalState.action,
            });
            if (!result || !result.ok) {
                this.portalState.error = result?.message || "No se ha podido comprobar el PIN.";
                return;
            }
            this.portalState.pin = "";
            this.portalState.authenticated = true;
            const launched = await this.portalLaunchAction(this.portalState.action);
            if (!launched) {
                this.portalState.error = "Esta función todavía no está disponible.";
            }
        } catch (_error) {
            this.portalState.error = "No hay conexión. Comprueba la red e inténtalo de nuevo.";
        } finally {
            this.portalState.loading = false;
        }
    },
});
