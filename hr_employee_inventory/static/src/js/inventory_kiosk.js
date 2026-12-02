/** @odoo-module **/

import { onMounted, onPatched, onWillUnmount, useState } from "@odoo/owl";
import { patch } from "@web/core/utils/patch";
import { rpc } from "@web/core/network/rpc";
import attendanceApp from "@hr_attendance/public_kiosk/public_kiosk_app";

// La tarjeta, los departamentos y el PIN pertenecen al módulo de portal.
// Esta extensión sólo añade una acción nueva; no toca el fichaje.
patch(attendanceApp.kioskAttendanceApp.prototype, {
    setup() {
        super.setup(...arguments);
        this.inventoryState = useState({
            operationId: 0, loading: false, searching: false, submitting: false,
            query: "", products: [], selectedProduct: null, locationId: "", quantity: "1",
            lines: [], confirming: false, completed: false, receipt: "", error: "",
        });
        this._inventoryResize = () => this.inventoryFitMobileViewport();
        onMounted(() => {
            window.addEventListener("resize", this._inventoryResize);
            window.visualViewport?.addEventListener("resize", this._inventoryResize);
            window.visualViewport?.addEventListener("scroll", this._inventoryResize);
            this.inventoryFitMobileViewport();
        });
        onPatched(() => this.inventoryFitMobileViewport());
        onWillUnmount(() => {
            window.removeEventListener("resize", this._inventoryResize);
            window.visualViewport?.removeEventListener("resize", this._inventoryResize);
            window.visualViewport?.removeEventListener("scroll", this._inventoryResize);
        });
    },

    inventoryFitMobileViewport() {
        const element = document.querySelector(".o_ep_inventory_screen");
        if (!element) return;
        if (!window.matchMedia("(max-width: 767px)").matches) {
            element.style.removeProperty("max-height");
            return;
        }
        const viewport = window.visualViewport;
        const height = viewport?.height || window.innerHeight;
        const top = element.getBoundingClientRect().top - (viewport?.offsetTop || 0);
        element.style.maxHeight = `${Math.max(150, Math.floor(height - Math.max(0, top) - 14))}px`;
    },

    switchDisplay(screen) {
        if (screen.startsWith("inventory_")) {
            this.state.active_display = screen;
            return;
        }
        return super.switchDisplay(...arguments);
    },

    kioskReturn() {
        if (this.state.active_display.startsWith("inventory_")) {
            return this.inventoryCancel();
        }
        return super.kioskReturn(...arguments);
    },

    async portalLaunchAction(code) {
        if (code === "inventory") {
            await this.inventoryOpen();
            return true;
        }
        return super.portalLaunchAction(...arguments);
    },

    async inventoryRpc(action, params = {}) {
        const response = await rpc(`/hr_employee_portal/inventory/${action}`, params);
        if (!response?.ok) {
            if (response?.code === "unauthorized") {
                this.portalState.pin = "";
                this.portalState.action = "inventory";
                this.portalState.error = response.message || "Introduce de nuevo el PIN.";
                this.switchDisplay("portal_pin");
            }
            throw new Error(response?.message || "No se pudo completar la operación.");
        }
        return response;
    },

    async inventoryOpen() {
        const s = this.inventoryState;
        s.loading = true;
        s.error = "";
        try {
            const result = await this.inventoryRpc("open");
            Object.assign(s, {
                operationId: result.operation_id,
                loading: false, searching: false, submitting: false,
                query: "", products: [], selectedProduct: null, locationId: "",
                quantity: "1", lines: [], confirming: false, completed: false,
                receipt: "", error: "",
            });
            this.switchDisplay("inventory_home");
        } catch (error) {
            s.error = error.message;
        } finally {
            s.loading = false;
        }
    },

    inventoryOnSkuKeydown(ev) {
        if (ev.key === "Enter") {
            ev.preventDefault();
            this.inventorySearch();
        }
    },

    async inventorySearch() {
        const s = this.inventoryState;
        if (s.searching || !s.query.trim()) return;
        s.error = "";
        s.searching = true;
        s.products = [];
        s.selectedProduct = null;
        try {
            const result = await this.inventoryRpc("search", { query: s.query.trim() });
            s.products = result.products || [];
            if (!s.products.length) {
                s.error = "No hay productos almacenables con ese SKU.";
            }
        } catch (error) {
            s.error = error.message;
        } finally {
            s.searching = false;
        }
    },

    inventorySelect(product) {
        const s = this.inventoryState;
        s.error = "";
        if (product.tracking !== "none") {
            s.error = "Este producto requiere lote o número de serie. No se puede incorporar desde esta pantalla.";
            return;
        }
        s.selectedProduct = product;
        s.products = [];
        s.locationId = String(product.locations[0]?.id || "");
        s.quantity = "1";
    },

    inventoryAddLine() {
        const s = this.inventoryState;
        const p = s.selectedProduct;
        s.error = "";
        if (!p) return;
        const quantity = Number(String(s.quantity).replace(",", "."));
        const loc = p.locations.find((l) => String(l.id) === String(s.locationId));
        if (!Number.isFinite(quantity) || quantity <= 0 || quantity > 1000000) {
            s.error = "La cantidad debe ser un número mayor que cero.";
            return;
        }
        const step = p.rounding || 1;
        if (Math.abs(quantity / step - Math.round(quantity / step)) > 1e-7) {
            s.error = `La cantidad debe respetar la unidad de medida (${p.uom}).`;
            return;
        }
        if (!loc) {
            s.error = "Selecciona una ubicación autorizada.";
            return;
        }
        const old = s.lines.find((l) => l.product_id === p.id && l.location_id === loc.id);
        if (old) {
            if (old.quantity + quantity > 1000000) {
                s.error = "Se ha superado el máximo de unidades de este SKU.";
                return;
            }
            old.quantity += quantity;
        } else {
            if (s.lines.length >= 50) {
                s.error = "Límite de 50 líneas por incorporación.";
                return;
            }
            s.lines.push({
                key: `${p.id}:${loc.id}`, product_id: p.id,
                sku: p.sku, name: p.name, location_id: loc.id,
                location_name: loc.name, quantity, uom: p.uom,
            });
        }
        s.query = "";
        s.selectedProduct = null;
        s.products = [];
        s.locationId = "";
        s.quantity = "1";
    },

    inventoryRemoveLine(key) {
        this.inventoryState.lines = this.inventoryState.lines.filter((l) => l.key !== key);
        this.inventoryState.confirming = false;
    },

    inventoryPrepareConfirm() {
        const s = this.inventoryState;
        if (!s.lines.length || s.submitting) return;
        s.error = "";
        s.confirming = true;
    },

    async inventorySubmit() {
        const s = this.inventoryState;
        if (s.submitting || s.completed || !s.confirming || !s.lines.length) return;
        s.submitting = true;
        s.error = "";
        try {
            const res = await this.inventoryRpc("confirm", {
                operation_id: s.operationId,
                lines: s.lines.map((l) => ({
                    product_id: l.product_id,
                    location_id: l.location_id,
                    quantity: l.quantity,
                })),
            });
            s.completed = true;
            s.confirming = false;
            s.receipt = res.name;
        } catch (error) {
            s.error = error.message;
        } finally {
            s.submitting = false;
        }
    },

    async inventoryCancel() {
        const s = this.inventoryState;
        if (s.loading || s.submitting) return;
        // Cancelar nunca genera movimientos; si fallara la red, una operación
        // borrador abandonada tampoco puede cambiar existencias por sí sola.
        try {
            if (s.operationId && !s.completed) {
                await this.inventoryRpc("cancel", { operation_id: s.operationId });
            }
        } catch (_error) {
            // No bloquear el regreso al menú por un error de red al cancelar.
        }
        s.confirming = false;
        s.operationId = 0;
        this.switchDisplay("portal_menu");
    },
});
