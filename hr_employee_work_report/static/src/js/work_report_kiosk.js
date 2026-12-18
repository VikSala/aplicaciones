/** @odoo-module **/

import { onMounted, onPatched, onWillUnmount, useState } from "@odoo/owl";
import { patch } from "@web/core/utils/patch";
import { rpc } from "@web/core/network/rpc";
import attendanceApp from "@hr_attendance/public_kiosk/public_kiosk_app";

// Campos persistidos en servidor (se guardan en bloque, no en localStorage).
const EMPTY_FORM = {
    vehicle_id: "", work_finished: "",
    travel1_enabled: false, travel1_depart: "", travel1_arrive: "",
    travel1_from: "", travel1_to: "",
    travel2_enabled: false, travel2_depart: "", travel2_arrive: "",
    travel2_from: "", travel2_to: "",
    work1_start: "", work1_end: "", work2_enabled: false,
    work2_start: "", work2_end: "", observations: "",
    draft_partida: "", draft_description: "",
};
const EMPTY_MATERIAL = { code: "", partida: "", origin: "", description: "", quantity: 1, unit: "ud" };
const EMPTY_DELIVERY = { warehouse: "", number: "", withdrawn_by: "", reference: "" };
const TIME_KEYS = [
    "travel1_depart", "travel1_arrive", "travel2_depart", "travel2_arrive",
    "work1_start", "work1_end", "work2_start", "work2_end",
];
const HHMM = /^(?:[01][0-9]|2[0-3]):[0-5][0-9]$/;

patch(attendanceApp.kioskAttendanceApp.prototype, {
    setup() {
        super.setup(...arguments);
        this.workReport = useState({
            loading: false, error: "", reports: [], conflict: false, daily: false, pauses: {}, pausesDirty: false,
            draftId: 0, step: "work_1",
            report: null, form: { ...EMPTY_FORM }, workLines: [],
            newPartida: "", newDescription: "", saveStatus: "",
            expanded: "", confirmDelete: false,
            participants: [],
            materialLines: [], deliveryLines: [], newMaterial: { ...EMPTY_MATERIAL },
            newDelivery: { ...EMPTY_DELIVERY }, materialEnabled: false, deliveryEnabled: false,
            customerSigner: "", signatureBusy: false,
            media: [], mediaUploading: false, mediaProgress: 0, mediaFileName: "",
            sharePreparing: false, shareReady: false, shareCanNative: false,
            shareSending: false, shareError: "", shareFileName: "",
        });
        this._reportFormTimer = null;
        this._reportFormGeneration = 0;
        this._reportFormSavedGeneration = 0;
        this._reportSavePromise = null;
        this._reportLineTimers = new Map();
        this._reportLineVersions = new Map();
        this._reportLineSavedVersions = new Map();
        this._reportLinePromises = new Map();
        this._reportExtraTimers = new Map();
        this._reportExtraVersions = new Map();
        this._reportExtraSaved = new Map();
        this._reportExtraPromises = new Map();
        this._reportFormSavedSnapshot = { ...EMPTY_FORM };
        // El PDF de compartir solo vive en memoria del navegador; nunca se
        // archiva ni queda expuesto como un nuevo adjunto público.
        this._reportShareBlob = null;
        this._reportShareFile = null;
        this._reportShareGeneration = 0;

        // El CardLayout del quiosco es compacto y, en móviles, puede recortar
        // los formularios largos. Medimos la altura visible real, también
        // cuando aparece el teclado o cambia la barra de navegación Android.
        this._reportResizeHandler = () => this.reportFitMobileViewport();
        onMounted(() => {
            window.addEventListener("resize", this._reportResizeHandler);
            window.visualViewport?.addEventListener("resize", this._reportResizeHandler);
            window.visualViewport?.addEventListener("scroll", this._reportResizeHandler);
            this.reportFitMobileViewport();
            this._reportSyncTimer = setInterval(() => void this.reportPoll(), 2000);
        });
        onPatched(() => this.reportFitMobileViewport());
        onWillUnmount(() => {
            clearInterval(this._reportSyncTimer);
            this.reportResetSaveState();
            this._reportShareBlob = null;
            this._reportShareFile = null;
            window.removeEventListener("resize", this._reportResizeHandler);
            window.visualViewport?.removeEventListener("resize", this._reportResizeHandler);
            window.visualViewport?.removeEventListener("scroll", this._reportResizeHandler);
        });
    },

    reportFitMobileViewport() {
        // No se altera el quiosco estándar ni las otras pantallas del portal.
        // El pequeño margen extra impide que la última acción quede tapada
        // por las barras del navegador o los gestos del sistema operativo.
        const report = document.querySelector(".o_ep_report_screen");
        if (!report) return;
        if (!window.matchMedia("(max-width: 767px)").matches) {
            report.style.removeProperty("max-height");
            return;
        }
        const viewport = window.visualViewport;
        const height = viewport?.height || window.innerHeight;
        const visualTop = viewport?.offsetTop || 0;
        const top = report.getBoundingClientRect().top - visualTop;
        const available = Math.max(140, Math.floor(height - Math.max(0, top) - 14));
        const heightCSS = `${available}px`;
        if (report.style.maxHeight !== heightCSS) {
            report.style.maxHeight = heightCSS;
        }
    },

    async reportRequest(route, params = {}) {
        if (params.report_id && !["get", "sync", "media/token"].includes(route)) {
            params = { ...params, reset_version: this._reportResetVersion };
        }
        const mutation = params.report_id && !["get", "sync", "media/token"].includes(route);
        if (mutation) this._reportMutationCounter = (this._reportMutationCounter || 0) + 1;
        let response;
        try { response = await rpc(`/hr_employee_portal/work_report/${route}`, params); }
        finally { if (mutation) this._reportMutationCounter++; }
        if (!response || !response.ok) {
            if (response?.code === "unauthorized") {
                this.portalState.error = response.message;
                this.switchDisplay("portal_pin");
            }
            const error = new Error(response?.message || "No se pudo completar la operación.");
            error.code = response?.code;
            throw error;
        }
        return response;
    },

    reportError(error) {
        this.workReport.error = error?.message || "Error de conexión. Inténtalo de nuevo.";
        if (error?.code === "conflict") this.workReport.conflict = true;
    },

    reportResetSaveState() {
        if (this._reportFormTimer) clearTimeout(this._reportFormTimer);
        this._reportFormTimer = null;
        for (const timer of this._reportLineTimers.values()) clearTimeout(timer);
        this._reportLineTimers.clear();
        this._reportLineVersions.clear();
        this._reportLineSavedVersions.clear();
        this._reportLinePromises.clear();
        for (const timer of this._reportExtraTimers.values()) clearTimeout(timer);
        this._reportExtraTimers.clear();
        this._reportExtraVersions.clear();
        this._reportExtraSaved.clear();
        this._reportExtraPromises.clear();
        this._reportFormGeneration = 0;
        this._reportFormSavedGeneration = 0;
        this._reportSavePromise = null;
        this.workReport.saveStatus = "";
    },

    reportActiveId() {
        return this.workReport.report?.id || this.workReport.draftId;
    },

    reportLoadData(report) {
        this.reportResetShare();
        this.reportResetSaveState();
        this.workReport.report = report;
        this._reportSyncRevision = report.revision;
        this._reportResetVersion = report.reset_version;
        this._reportSignatureBaseline = report.customer_signature || "";
        this._reportOperatorBaseline = (report.operator_signatures || []).find(r => r.employee_id === this.portalEmployeeId)?.image || "";
        this._reportRowBaseline = new Map();
        for (const [kind, rows] of [["line", report.work_lines], ["material", report.materials], ["delivery", report.deliveries]]) {
            for (const row of rows || []) this._reportRowBaseline.set(`${kind}:${row.id}`, { ...row });
        }
        this.workReport.conflict = false;
        this.workReport.draftId = report.id;
        this.workReport.form = { ...EMPTY_FORM, ...(report.form || {}) };
        this._reportFormSavedSnapshot = { ...this.workReport.form };
        this.workReport.participants = (report.participants || []).map((item) => ({ ...item }));
        this.workReport.materialLines = (report.materials || []).map((item) => ({ ...item }));
        this.workReport.deliveryLines = (report.deliveries || []).map((item) => ({ ...item }));
        this.workReport.materialEnabled = this.workReport.materialLines.length > 0;
        this.workReport.deliveryEnabled = this.workReport.deliveryLines.length > 0;
        this.workReport.newMaterial = { ...EMPTY_MATERIAL };
        this.workReport.newDelivery = { ...EMPTY_DELIVERY };
        this.workReport.customerSigner = report.customer_signer || "";
        this.workReport.media = (report.media || []).map((item) => ({ ...item }));
        this.workReport.workLines = (report.work_lines || []).map((line) => ({ ...line }));
        this.workReport.newPartida = this.workReport.form.draft_partida || "";
        this.workReport.newDescription = this.workReport.form.draft_description || "";
    },

    reportAutosaveNewLine() {
        this.workReport.form.draft_partida = this.workReport.newPartida;
        this.workReport.form.draft_description = this.workReport.newDescription;
        this.reportAutosave();
    },

    reportAutosave() {
        this.reportResetShare();
        if (!this.reportActiveId() || this.workReport.confirmDelete) return;
        this._reportFormGeneration++;
        this.workReport.saveStatus = "pending";
        if (this._reportFormTimer) clearTimeout(this._reportFormTimer);
        this._reportFormTimer = setTimeout(() => {
            void this.reportFlushForm().catch((error) => this.reportError(error));
        }, 800);
    },

    reportSetFlag(field, value) {
        const form = this.workReport.form;
        if (form[field] === Boolean(value)) return;
        form[field] = Boolean(value);
        if (field === "travel1_enabled" && !value) {
            form.travel1_depart = ""; form.travel1_arrive = "";
            form.travel1_from = ""; form.travel1_to = "";
            form.travel2_enabled = false;
            form.travel2_depart = ""; form.travel2_arrive = "";
            form.travel2_from = ""; form.travel2_to = "";
        }
        if (field === "travel2_enabled" && !value) {
            form.travel2_depart = ""; form.travel2_arrive = "";
            form.travel2_from = ""; form.travel2_to = "";
        }
        if (field === "work2_enabled" && !value) {
            form.work2_start = ""; form.work2_end = "";
        }
        if (field === "work2_enabled" && value && this.state.active_display !== "reports_wizard") return;
        this.reportAutosave();
    },

    reportSetVehicle(value) {
        if (value === this.workReport.form.vehicle_id) return;
        this.workReport.form.vehicle_id = value;
        this.reportAutosave();
    },

    reportSetFinished(value) {
        this.workReport.form.work_finished = value;
        this.reportAutosave();
    },

    reportValidateTimes() {
        for (const key of TIME_KEYS) {
            const val = this.workReport.form[key];
            if (val && !HHMM.test(val)) {
                this.workReport.error = "Introduce las horas en formato HH:MM.";
                return false;
            }
        }
        return true;
    },

    async reportFlushForm() {
        if (this._reportFormTimer) clearTimeout(this._reportFormTimer);
        this._reportFormTimer = null;
        if (!this.reportActiveId() || !this.reportValidateTimes()) return false;
        if (this._reportSavePromise) {
            try {
                await this._reportSavePromise;
            } catch (error) {
                this.reportError(error);
                return false;
            }
        }
        if (this._reportFormSavedGeneration >= this._reportFormGeneration) return true;
        const promise = (async () => {
            while (this._reportFormSavedGeneration < this._reportFormGeneration) {
                const generation = this._reportFormGeneration;
                // En partes colectivos nunca se envían campos que este móvil no ha modificado:
                // así otro operario puede editar otra sección sin que la sobrescribamos.
                const snapshot = Object.fromEntries(Object.entries(this.workReport.form)
                    .filter(([key, value]) => this._reportFormSavedSnapshot[key] !== value));
                if (Object.keys(snapshot).length) {
                    this.workReport.saveStatus = "saving";
                    const result = await this.reportRequest("details/update", {
                        report_id: this.reportActiveId(), details: snapshot, expected: { ...this._reportFormSavedSnapshot },
                    });
                    this.workReport.report = result.report;
                    for (const key of Object.keys(snapshot)) {
                        this._reportFormSavedSnapshot[key] = result.report.form[key];
                        if (this.workReport.form[key] === snapshot[key]) this.workReport.form[key] = result.report.form[key];
                    }
                }
                this._reportFormSavedGeneration = generation;
            }
            this.workReport.saveStatus = "saved";
        })();
        this._reportSavePromise = promise;
        try {
            await promise;
            return true;
        } catch (error) {
            this.workReport.saveStatus = "error";
            this.reportError(error);
            return false;
        } finally {
            if (this._reportSavePromise === promise) this._reportSavePromise = null;
        }
    },

    reportLineChanged(line) {
        this.reportResetShare();
        const next = (this._reportLineVersions.get(line.id) || 0) + 1;
        this._reportLineVersions.set(line.id, next);
        this.workReport.saveStatus = "pending";
        if (this._reportLineTimers.has(line.id)) clearTimeout(this._reportLineTimers.get(line.id));
        this._reportLineTimers.set(line.id, setTimeout(() => {
            void this.reportFlushLine(line).catch((error) => this.reportError(error));
        }, 800));
    },

    async reportFlushLine(line) {
        if (this._reportLineTimers.has(line.id)) clearTimeout(this._reportLineTimers.get(line.id));
        this._reportLineTimers.delete(line.id);
        if (!this.reportActiveId()) return false;
        if (this._reportLinePromises.has(line.id)) {
            try {
                await this._reportLinePromises.get(line.id);
            } catch (error) {
                this.reportError(error);
                return false;
            }
        }
        const saved = this._reportLineSavedVersions.get(line.id) || 0;
        if (saved >= (this._reportLineVersions.get(line.id) || 0)) return true;
        const promise = (async () => {
            while ((this._reportLineSavedVersions.get(line.id) || 0) < (this._reportLineVersions.get(line.id) || 0)) {
                const version = this._reportLineVersions.get(line.id);
                const { partida, description } = line;
                const response = await this.reportRequest("line/update", {
                    report_id: this.reportActiveId(), line_id: line.id,
                    partida, description, expected: this._reportRowBaseline.get(`line:${line.id}`),
                });
                this._reportRowBaseline.set(`line:${line.id}`, { ...response.line });
                if (line.partida === partida) line.partida = response.line.partida;
                if (line.description === description) line.description = response.line.description;
                this._reportLineSavedVersions.set(line.id, version);
            }
        })();
        this._reportLinePromises.set(line.id, promise);
        try {
            await promise;
            return true;
        } catch (error) {
            this.workReport.saveStatus = "error";
            this.reportError(error);
            return false;
        } finally {
            if (this._reportLinePromises.get(line.id) === promise) this._reportLinePromises.delete(line.id);
        }
    },

    async reportFlushAll() {
        const formSaved = await this.reportFlushForm();
        if (!formSaved) return false;
        for (const line of [...this.workReport.workLines]) {
            if (!(await this.reportFlushLine(line))) return false;
        }
        for (const line of [...this.workReport.materialLines]) {
            if (!(await this.reportFlushExtra("material", line))) return false;
        }
        for (const line of [...this.workReport.deliveryLines]) {
            if (!(await this.reportFlushExtra("delivery", line))) return false;
        }
        return true;
    },

    reportApplyList(response, force = false) {
        const state = this.workReport;
        state.reports = response.reports || [];
        const daily = response.daily || false;
        if (force || daily.id !== state.daily?.id || daily.version !== state.daily?.version ||
                daily.delivery_state !== state.daily?.delivery_state) {
            if (!force && state.pausesDirty) {
                state.error = "El parte diario ha cambiado. Revisa las pausas antes de guardarlas.";
            }
            if (force || !daily || daily.delivery_state !== "draft" || daily.id !== state.daily?.id || !state.pausesDirty) {
                state.pauses = { ...daily.pauses };
                state.pausesDirty = false;
            }
            state.daily = daily;
        }
    },

    async reportFinishDay() {
        const state = this.workReport;
        if (state.loading || state.daily?.delivery_state !== "draft") return;
        state.loading = true;
        state.error = "";
        this._reportMutationCounter = (this._reportMutationCounter || 0) + 1;
        try {
            const result = await this.reportRequest("daily/finish", {
                daily_id: state.daily.id, version: state.daily.version, pauses: { ...state.pauses },
            });
            state.daily = result.daily;
            state.pauses = { ...result.daily.pauses };
            state.pausesDirty = false;
            this.displayNotification("Parte diario finalizado");
        } catch (error) { this.reportError(error); }
        finally { state.loading = false; this._reportMutationCounter++; }
    },

    async portalOpenReports() {
        this.workReport.error = "";
        this.workReport.loading = true;
        try {
            const response = await this.reportRequest("list");
            this.reportApplyList(response, true);
            this.workReport.report = null;
            this.workReport.draftId = 0;
            this.reportResetSaveState();
            this.switchDisplay("reports_home");
        } catch (error) {
            this.reportError(error);
            this.displayNotification(this.workReport.error);
        } finally {
            this.workReport.loading = false;
        }
    },

    kioskReturn() {
        if (["reports_edit", "reports_wizard"].includes(this.state.active_display)) {
            void this.reportBackToList();
            return;
        }
        return super.kioskReturn(...arguments);
    },

    async reportBackToList() {
        if (this.workReport.loading || this.workReport.mediaUploading) return;
        if (this.reportActiveId() && !(await this.reportFlushAll())) return;
        this.reportResetShare();
        await this.portalOpenReports();
    },

    reportWizardSteps() {
        const f = this.workReport.form;
        return ["work_1", "work2_choice", ...(f.work2_enabled ? ["work_2"] : []),
            "vehicle", "finished", "travel_choice",
            ...(f.travel1_enabled ? ["travel_1", "travel2_choice"] : []),
            ...(f.travel1_enabled && f.travel2_enabled ? ["travel_2"] : []),
            "work_lines", "materials_choice", ...(this.workReport.materialEnabled ? ["materials"] : []),
            "deliveries_choice", ...(this.workReport.deliveryEnabled ? ["deliveries"] : []),
            "observations", "signatures", "media", "finish"];
    },

    reportWizardIndex() {
        return Math.max(1, this.reportWizardSteps().indexOf(this.workReport.step) + 1);
    },

    reportWizardPercent() {
        return `${Math.round(100 * this.reportWizardIndex() / this.reportWizardSteps().length)}%`;
    },

    reportRequireWorkHours(includeSecond = false) {
        const f = this.workReport.form;
        const minutes = (value) => {
            if (!HHMM.test(value || "")) return null;
            const [hour, minute] = value.split(":").map(Number);
            return hour * 60 + minute;
        };
        const start1 = minutes(f.work1_start), end1 = minutes(f.work1_end);
        if (start1 === null || end1 === null || end1 <= start1) {
            this.workReport.error = "El primer intervalo es obligatorio: indica Inicio 1 y Fin 1, con fin posterior al inicio.";
            return false;
        }
        if (includeSecond && f.work2_enabled) {
            const start2 = minutes(f.work2_start), end2 = minutes(f.work2_end);
            if (start2 === null || end2 === null || end2 <= start2) {
                this.workReport.error = "Completa el segundo intervalo: Inicio 2 y Fin 2 deben ser válidos.";
                return false;
            }
            if (Math.max(start1, start2) < Math.min(end1, end2)) {
                this.workReport.error = "Los intervalos de trabajo no pueden solaparse.";
                return false;
            }
        }
        return true;
    },

    reportWizardValidateStep() {
        const step = this.workReport.step;
        if (step === "work_1" && !this.reportRequireWorkHours()) return false;
        if (step === "work_2" && !this.reportRequireWorkHours(true)) return false;
        if (step === "travel_1" || step === "travel_2") {
            const prefix = step === "travel_1" ? "travel1" : "travel2";
            const f = this.workReport.form;
            if (!HHMM.test(f[`${prefix}_depart`] || "") || !HHMM.test(f[`${prefix}_arrive`] || "") ||
                f[`${prefix}_arrive`] <= f[`${prefix}_depart`]) {
                this.workReport.error = "Completa la salida y llegada del desplazamiento; la llegada debe ser posterior a la salida.";
                return false;
            }
        }
        if (step === "materials" && this.reportHasUnadded("material")) {
            this.workReport.error = "Pulsa «Añadir material» antes de continuar.";
            return false;
        }
        if (step === "deliveries" && this.reportHasUnadded("delivery")) {
            this.workReport.error = "Pulsa «Añadir albarán» antes de continuar.";
            return false;
        }
        if (step === "work_lines" && (this.workReport.newPartida.trim() || this.workReport.newDescription.trim())) {
            this.workReport.error = "Pulsa «Añadir trabajo» para guardar la descripción antes de continuar.";
            return false;
        }
        return this.reportValidateTimes();
    },

    async reportNext() {
        if (this.workReport.loading || this.workReport.mediaUploading) return;
        this.workReport.error = "";
        if (!this.reportWizardValidateStep()) return;
        this.workReport.loading = true;
        try {
            if (!(await this.reportFlushAll())) return;
            const steps = this.reportWizardSteps();
            const next = steps[steps.indexOf(this.workReport.step) + 1];
            if (next) this.workReport.step = next;
        } catch (error) { this.reportError(error); }
        finally { this.workReport.loading = false; }
    },

    async reportPrevious() {
        if (this.workReport.loading || this.workReport.mediaUploading) return;
        this.workReport.error = "";
        const steps = this.reportWizardSteps();
        const i = steps.indexOf(this.workReport.step);
        if (i <= 0) return this.reportBackToList();
        this.workReport.loading = true;
        try {
            if (await this.reportFlushAll()) this.workReport.step = steps[i - 1];
        } catch (error) { this.reportError(error); }
        finally { this.workReport.loading = false; }
    },

    async reportFinishWizard() {
        if (this.workReport.loading || this.workReport.mediaUploading || !this.reportActiveId()) return;
        this.workReport.error = "";
        if (!this.reportRequireWorkHours(true)) return;
        this.workReport.loading = true;
        try {
            if (!(await this.reportFlushAll())) return;
            const result = await this.reportRequest("questionnaire/complete", { report_id: this.reportActiveId() });
            this.reportLoadData(result.report);
            this.workReport.expanded = "";
            this.switchDisplay("reports_edit");
        } catch (error) { this.reportError(error); }
        finally { this.workReport.loading = false; }
    },

    reportOpenLoaded() {
        Object.assign(this.workReport, { step: "work_1", expanded: "", confirmDelete: false });
        this.switchDisplay(this.workReport.report.questionnaire_completed ? "reports_edit" : "reports_wizard");
    },

    async reportEdit(reportId) {
        if (this.workReport.mediaUploading) return;
        this.workReport.loading = true;
        this.workReport.error = "";
        try {
            const response = await this.reportRequest("get", { report_id: reportId });
            const report = response.report;
            this.reportLoadData(report);
            this.reportOpenLoaded();
        } catch (error) {
            this.reportError(error);
        } finally {
            this.workReport.loading = false;
        }
    },

    async reportToggleSection(section) {
        if (this.workReport.mediaUploading) return;
        this.reportResetShare();
        if (this.workReport.expanded === section) {
            if (!(await this.reportFlushAll())) return;
            this.workReport.expanded = "";
        } else {
            if (!(await this.reportFlushAll())) return;
            this.workReport.expanded = section;
        }
    },

    async reportSaveEdit() {
        if (this.workReport.loading || this.workReport.mediaUploading || !this.workReport.report) return false;
        if (!(await this.reportFlushAll())) return false;
        this.workReport.expanded = "";
        this.workReport.saveStatus = "saved";
        return true;
    },

    async reportAddLine() {
        if (this.workReport.loading || !this.reportActiveId()) return;
        const partida = this.workReport.newPartida.trim();
        const description = this.workReport.newDescription.trim();
        if (!description) {
            this.workReport.error = "Describe el trabajo antes de añadirlo.";
            return;
        }
        if (!(await this.reportFlushForm())) return;
        this.workReport.loading = true;
        this.workReport.error = "";
        try {
            const response = await this.reportRequest("line/add", {
                report_id: this.reportActiveId(), partida, description,
            });
            this.workReport.workLines.push({ ...response.line });
            this._reportRowBaseline.set(`line:${response.line.id}`, { ...response.line });
            this.workReport.newPartida = "";
            this.workReport.newDescription = "";
            this.reportAutosaveNewLine();
        } catch (error) {
            this.reportError(error);
        } finally {
            this.workReport.loading = false;
        }
    },

    async reportRemoveLine(line) {
        if (this.workReport.loading || !this.reportActiveId()) return;
        this.workReport.loading = true;
        this.workReport.error = "";
        if (this._reportLineTimers.has(line.id)) clearTimeout(this._reportLineTimers.get(line.id));
        this._reportLineTimers.delete(line.id);
        try {
            if (this._reportLinePromises.has(line.id)) await this._reportLinePromises.get(line.id);
            await this.reportRequest("line/delete", {
                report_id: this.reportActiveId(), line_id: line.id, expected: this._reportRowBaseline.get(`line:${line.id}`),
            });
            this.workReport.workLines = this.workReport.workLines.filter((item) => item.id !== line.id);
            this._reportLineVersions.delete(line.id);
            this._reportLineSavedVersions.delete(line.id);
        } catch (error) {
            this.reportError(error);
        } finally {
            this.workReport.loading = false;
        }
    },

    async reportAskDelete() {
        if (this.workReport.loading || this.workReport.mediaUploading || !this.workReport.report) return;
        this.workReport.error = "";
        if (!(await this.reportFlushAll())) return;
        this.workReport.loading = true;
        try {
            const response = await this.reportRequest("get", { report_id: this.reportActiveId() });
            this._reportResetRevision = response.report.revision;
            if (response.report.reset_version !== this._reportResetVersion) this.reportLoadData(response.report);
            this.workReport.confirmDelete = true;
        } catch (error) { this.reportError(error); }
        finally { this.workReport.loading = false; }
    },
    reportCancelDelete() {
        this.workReport.confirmDelete = false;
    },
    async reportDelete() {
        if (this.workReport.loading || !this.workReport.confirmDelete || !this.workReport.report) return;
        this.workReport.loading = true;
        this.workReport.error = "";
        try {
            // No reenvía cambios locales que el usuario desea descartar.
            if (this._reportSavePromise || this._reportLinePromises.size || this._reportExtraPromises.size) {
                throw new Error("Hay cambios guardándose. Espera a que termine el guardado y confirma de nuevo.");
            }
            const response = await this.reportRequest("reset", {
                report_id: this.reportActiveId(), revision: this._reportResetRevision,
            });
            this.reportLoadData(response.report);
            this.reportOpenLoaded();
        } catch (error) { this.reportError(error); }
        finally { this.workReport.loading = false; }
    },

    reportMergeRemote(report) {
        const state = this.workReport;
        const baseline = this._reportFormSavedSnapshot;
        for (const [field, value] of Object.entries(report.form || {})) {
            if (state.form[field] === baseline[field]) {
                state.form[field] = value;
                baseline[field] = value;
                if (field === "draft_partida") state.newPartida = value;
                if (field === "draft_description") state.newDescription = value;
            }
        }
        for (const [kind, field, remote] of [["line", "workLines", report.work_lines],
            ["material", "materialLines", report.materials], ["delivery", "deliveryLines", report.deliveries]]) {
            const old = state[field];
            const rows = [];
            for (const incoming of remote || []) {
                const key = `${kind}:${incoming.id}`;
                const local = old.find(r => r.id === incoming.id);
                const base = this._reportRowBaseline.get(key);
                if (!local || !base) {
                    rows.push({ ...incoming });
                    this._reportRowBaseline.set(key, { ...incoming });
                    continue;
                }
                for (const name of Object.keys(incoming)) {
                    if (String(local[name]) === String(base[name])) {
                        local[name] = incoming[name];
                        base[name] = incoming[name];
                    }
                }
                rows.push(local);
            }
            for (const local of old) {
                if (rows.some(r => r.id === local.id)) continue;
                const base = this._reportRowBaseline.get(`${kind}:${local.id}`);
                if (base && Object.keys(base).some(k => String(local[k]) !== String(base[k]))) {
                    // No descartar silenciosamente una edición local de una fila borrada.
                    rows.push(local);
                    state.conflict = true;
                    state.error = "Otro operario eliminó una línea que estabas editando. Actualiza el parte.";
                } else {
                    this._reportRowBaseline.delete(`${kind}:${local.id}`);
                }
            }
            state[field] = rows;
        }
        state.participants = (report.participants || []).map(r => ({ ...r }));
        state.media = (report.media || []).map(r => ({ ...r }));
        if (state.materialLines.length) state.materialEnabled = true;
        if (state.deliveryLines.length) state.deliveryEnabled = true;
        if (!document.getElementById("o_ep_signature_customer")?.dataset.signed) {
            if (state.customerSigner === (state.report.customer_signer || "")) state.customerSigner = report.customer_signer || "";
            this._reportSignatureBaseline = report.customer_signature || "";
        }
        if (!document.getElementById("o_ep_signature_operator")?.dataset.signed) {
            this._reportOperatorBaseline = (report.operator_signatures || []).find(r => r.employee_id === this.portalEmployeeId)?.image || "";
        }
        state.report = report;
        this._reportSyncRevision = report.revision;
        // Si un compañero desactiva un tramo mientras está abierto, regresar
        // a su pregunta de elección en vez de dejar una pantalla sin contenido.
        if (this.state.active_display === "reports_wizard" && !this.reportWizardSteps().includes(state.step)) {
            state.step = ({work_2: "work2_choice", travel_1: "travel_choice",
                travel2_choice: "travel_choice", travel_2: "travel_choice",
                materials: "materials_choice", deliveries: "deliveries_choice"})[state.step] || "work_1";
        }
    },

    async reportPoll() {
        const screen = this.state.active_display;
        if (!["reports_home", "reports_edit", "reports_wizard"].includes(screen) || this._reportPolling || document.hidden ||
            this.workReport.loading || this.workReport.mediaUploading || this.workReport.sharePreparing ||
            this.workReport.shareReady || this.workReport.confirmDelete) return;
        const id = screen !== "reports_home" ? this.reportActiveId() : null;
        this._reportPolling = true;
        const mutation = this._reportMutationCounter || 0;
        try {
            const response = await this.reportRequest("sync", { report_id: id, revision: this._reportSyncRevision });
            if (this.state.active_display !== screen || (id && id !== this.reportActiveId()) ||
                mutation !== (this._reportMutationCounter || 0)) return;
            if (!id) { this.reportApplyList(response); return; }
            if (!response.report) return;
            const reset = response.report.reset_version !== this._reportResetVersion;
            if (reset) {
                if (this._reportSavePromise || this._reportLinePromises.size || this._reportExtraPromises.size) return;
                this.reportLoadData(response.report);
                this.workReport.error = "El parte se ha restablecido por otro participante.";
                this.reportOpenLoaded();
                return;
            }
            if (this._reportSavePromise || this._reportLinePromises.size || this._reportExtraPromises.size ||
                this.workReport.loading || this.workReport.mediaUploading || this.workReport.sharePreparing ||
                this.workReport.confirmDelete) return;
            this.reportMergeRemote(response.report);
        } catch (error) {
            if (id && this.state.active_display === screen && id === this.reportActiveId() &&
                ["forbidden", "expired"].includes(error.code)) {
                this.reportResetSaveState();
                this.workReport.report = null;
                this.workReport.draftId = 0;
                await this.portalOpenReports();
                this.workReport.error = error.message;
            }
        } finally { this._reportPolling = false; }
    },

    async reportRefreshShared() {
        if (this.workReport.loading || !this.reportActiveId()) return;
        if (this.workReport.conflict) {
            if (!window.confirm("Descartar los cambios locales no guardados y cargar la versión actual del parte?")) return;
            if (this._reportSavePromise || this._reportLinePromises.size || this._reportExtraPromises.size) return;
            this.reportResetSaveState();
        } else {
            if (this.reportHasUnadded("material") || this.reportHasUnadded("delivery")) {
                this.workReport.error = "Primero añade las líneas que estás escribiendo antes de actualizar.";
                return;
            }
            if (!(await this.reportFlushAll())) return;
        }
        const step = this.workReport.step;
        const wasWizard = this.state.active_display === "reports_wizard";
        const resetVersion = this._reportResetVersion;
        await this.reportEdit(this.reportActiveId());
        if (wasWizard && this.state.active_display === "reports_wizard" &&
            resetVersion === this._reportResetVersion && this.reportWizardSteps().includes(step)) {
            this.workReport.step = step;
        }
    },

    async reportMediaSelected(event) {
        const input = event.target;
        const files = Array.from(input?.files || []);
        if (input) input.value = "";
        if (!files.length || !this.reportActiveId() || this.workReport.mediaUploading) return;
        this.workReport.error = "";
        if (!(await this.reportFlushAll())) return;
        this.workReport.mediaUploading = true;
        try {
            for (const file of files) {
                if (file.size > 200 * 1024 * 1024) {
                    throw new Error(`«${file.name}» supera los 200 MB permitidos.`);
                }
                const token = await this.reportRequest("media/token", { report_id: this.reportActiveId() });
                this.workReport.mediaFileName = file.name;
                this.workReport.mediaProgress = 0;
                const item = await new Promise((resolve, reject) => {
                    const data = new FormData();
                    data.append("csrf_token", token.csrf_token);
                    data.append("report_id", String(this.reportActiveId()));
                    data.append("reset_version", String(this._reportResetVersion));
                    data.append("file", file, file.name);
                    const xhr = new XMLHttpRequest();
                    xhr.open("POST", "/hr_employee_portal/work_report/media/upload", true);
                    xhr.withCredentials = true;
                    xhr.upload.onprogress = (progress) => {
                        if (progress.lengthComputable && progress.total) {
                            this.workReport.mediaProgress = Math.min(100,
                                Math.round((progress.loaded / progress.total) * 100));
                        }
                    };
                    xhr.onerror = () => reject(new Error("No se pudo enviar el archivo. Comprueba tu conexión."));
                    xhr.onabort = () => reject(new Error("Subida interrumpida."));
                    xhr.onload = () => {
                        let response;
                        try { response = JSON.parse(xhr.responseText); }
                        catch { return reject(new Error("Respuesta inesperada del servidor al subir el archivo.")); }
                        if (xhr.status < 200 || xhr.status >= 300 || !response?.ok) {
                            return reject(new Error(response?.message || "No se pudo subir el archivo."));
                        }
                        resolve(response.media);
                    };
                    xhr.send(data);
                });
                this.workReport.media.push(item);
                this.workReport.mediaProgress = 100;
            }
        } catch (error) {
            this.reportError(error);
        } finally {
            this.workReport.mediaUploading = false;
            this.workReport.mediaFileName = "";
            this.workReport.mediaProgress = 0;
        }
    },

    reportMediaUrl(item) {
        return `/hr_employee_portal/work_report/media/view/${Number(this.reportActiveId())}/${Number(item.id)}`;
    },

    reportMediaSize(size) {
        return `${(Number(size || 0) / (1024 * 1024)).toFixed(1)} MB`;
    },

    async reportMediaDelete(item) {
        if (this.workReport.loading || this.workReport.mediaUploading) return;
        if (!window.confirm(`¿Eliminar «${item.name}» del borrador?`)) return;
        this.workReport.loading = true;
        this.workReport.error = "";
        try {
            await this.reportRequest("media/delete", {
                report_id: this.reportActiveId(), media_id: item.id,
            });
            this.workReport.media = this.workReport.media.filter((row) => row.id !== item.id);
        } catch (error) {
            this.reportError(error);
        } finally {
            this.workReport.loading = false;
        }
    },

    async reportPreview() {
        if (!this.workReport.report || this.workReport.loading || this.workReport.mediaUploading) return;
        // Abrir la pestaña DURANTE el toque del usuario evita el bloqueo de
        // popups de Safari/Chrome móvil tras los await del autoguardado.
        const pdfTab = window.open("about:blank", "_blank");
        if (pdfTab) {
            pdfTab.opener = null;
            pdfTab.document.title = "Preparando PDF";
            pdfTab.document.body.textContent = "Preparando la previsualización del parte...";
        }
        if (!(await this.reportSaveEdit())) {
            if (pdfTab) pdfTab.close();
            return;
        }
        try {
            const response = await this.reportRequest("get", { report_id: this.reportActiveId() });
            this.workReport.report = response.report;
            const path = `/hr_employee_portal/work_report/pdf/${Number(this.reportActiveId())}`;
            if (pdfTab && !pdfTab.closed) {
                pdfTab.location.replace(path);
            } else {
                // Alternativa sin popups: pantalla con enlace manual al PDF.
                this.switchDisplay("reports_preview");
            }
        } catch (error) {
            if (pdfTab) pdfTab.close();
            this.reportError(error);
        }
    },


    reportResetShare() {
        this._reportShareGeneration = (this._reportShareGeneration || 0) + 1;
        this._reportShareBlob = null;
        this._reportShareFile = null;
        if (this.workReport) {
            this.workReport.sharePreparing = false;
            this.workReport.shareReady = false;
            this.workReport.shareCanNative = false;
            this.workReport.shareSending = false;
            this.workReport.shareError = "";
            this.workReport.shareFileName = "";
        }
    },

    reportShareFileName() {
        const report = this.workReport.report || {};
        const raw = `Parte_${report.pv || "PV"}_${report.name || "borrador"}`;
        const safe = raw.replace(/[^a-zA-Z0-9._-]+/g, "_").slice(0, 115);
        return `${safe}.pdf`;
    },

    async reportPrepareShare() {
        if (!this.workReport.report || this.workReport.loading ||
            this.workReport.mediaUploading || this.workReport.sharePreparing ||
            this.workReport.shareSending) return;
        this.reportResetShare();
        this.workReport.error = "";
        if (this.workReport.newPartida.trim() || this.workReport.newDescription.trim() ||
            this.reportHasUnadded("material") || this.reportHasUnadded("delivery")) {
            this.workReport.error = "Añade primero los trabajos, materiales o albaranes que estás escribiendo.";
            return;
        }
        const generation = this._reportShareGeneration;
        this.workReport.sharePreparing = true;
        try {
            // Guarda todas las respuestas ANTES de pedir el PDF al servidor.
            if (!(await this.reportSaveEdit())) {
                throw new Error(this.workReport.error || "No se pudieron guardar los cambios del parte.");
            }
            const reportId = Number(this.reportActiveId());
            const response = await fetch(`/hr_employee_portal/work_report/pdf/${reportId}`, {
                method: "GET", credentials: "same-origin", cache: "no-store",
                headers: { Accept: "application/pdf" },
            });
            if (!response.ok || !(response.headers.get("content-type") || "").toLowerCase().includes("application/pdf")) {
                throw new Error("No se pudo preparar el PDF. Comprueba tu sesión e inténtalo de nuevo.");
            }
            const blob = await response.blob();
            const signature = new Uint8Array(await blob.slice(0, 5).arrayBuffer());
            if (blob.size < 5 || String.fromCharCode(...signature) !== "%PDF-") {
                throw new Error("El servidor no ha devuelto un documento PDF válido.");
            }
            if (generation !== this._reportShareGeneration ||
                reportId !== Number(this.reportActiveId())) return;
            const filename = this.reportShareFileName();
            let file = null;
            if (typeof File === "function") {
                file = new File([blob], filename, { type: "application/pdf" });
            }
            let nativeSupported = false;
            try {
                nativeSupported = Boolean(window.isSecureContext && file &&
                    typeof navigator.share === "function" &&
                    typeof navigator.canShare === "function" &&
                    navigator.canShare({ files: [file] }));
            } catch (_) {
                nativeSupported = false;
            }
            this._reportShareBlob = blob;
            this._reportShareFile = file;
            this.workReport.shareFileName = filename;
            this.workReport.shareCanNative = nativeSupported;
            this.workReport.shareReady = true;
        } catch (error) {
            if (generation === this._reportShareGeneration) {
                this.workReport.shareError = error?.message || "No se pudo preparar el PDF.";
            }
        } finally {
            if (generation === this._reportShareGeneration) {
                this.workReport.sharePreparing = false;
            }
        }
    },

    async reportShareNative() {
        if (!this.workReport.shareReady || !this.workReport.shareCanNative ||
            this.workReport.shareSending || !this._reportShareFile) return;
        this.workReport.shareError = "";
        this.workReport.shareSending = true;
        try {
            // navigator.share() se invoca sin otro await: requiere el toque
            // directo del usuario para conservar la activación del navegador.
            await navigator.share({
                files: [this._reportShareFile],
                title: "Parte de trabajo ÓPTIMA",
            });
            this.reportResetShare();
        } catch (error) {
            if (error?.name !== "AbortError") {
                this.workReport.shareError =
                    "El navegador no pudo compartir el archivo. Prueba a descargarlo.";
            }
        } finally {
            this.workReport.shareSending = false;
        }
    },

    reportShareDownload() {
        if (!this.workReport.shareReady || !this._reportShareBlob) return;
        const url = URL.createObjectURL(this._reportShareBlob);
        const anchor = document.createElement("a");
        anchor.href = url;
        anchor.download = this.workReport.shareFileName || "parte-de-trabajo.pdf";
        anchor.style.display = "none";
        document.body.appendChild(anchor);
        try {
            anchor.click();
        } finally {
            anchor.remove();
            // Retrasamos la revocación para que Safari y Chrome móvil
            // terminen de iniciar la descarga antes de liberar el Blob.
            setTimeout(() => URL.revokeObjectURL(url), 60000);
        }
    },

    reportShareCancel() {
        if (this.workReport.shareSending) return;
        this.reportResetShare();
    },

    reportHasUnadded(kind) {
        const row = kind === "material" ? this.workReport.newMaterial : this.workReport.newDelivery;
        const empty = kind === "material" ? EMPTY_MATERIAL : EMPTY_DELIVERY;
        return Object.keys(empty).some((key) => String(row[key] ?? "") !== String(empty[key] ?? ""));
    },

    reportExtraChanged(kind, line) {
        const key = `${kind}:${line.id}`;
        const version = (this._reportExtraVersions.get(key) || 0) + 1;
        this._reportExtraVersions.set(key, version);
        this.workReport.saveStatus = "pending";
        if (this._reportExtraTimers.has(key)) clearTimeout(this._reportExtraTimers.get(key));
        this._reportExtraTimers.set(key, setTimeout(() => {
            void this.reportFlushExtra(kind, line).catch((error) => this.reportError(error));
        }, 850));
    },

    async reportFlushExtra(kind, line) {
        const key = `${kind}:${line.id}`;
        if (this._reportExtraTimers.has(key)) clearTimeout(this._reportExtraTimers.get(key));
        this._reportExtraTimers.delete(key);
        if (this._reportExtraPromises.has(key)) {
            try { await this._reportExtraPromises.get(key); }
            catch (error) { this.reportError(error); return false; }
        }
        if ((this._reportExtraSaved.get(key) || 0) >= (this._reportExtraVersions.get(key) || 0)) return true;
        const promise = (async () => {
            while ((this._reportExtraSaved.get(key) || 0) < (this._reportExtraVersions.get(key) || 0)) {
                const version = this._reportExtraVersions.get(key);
                const data = { ...line };
                delete data.id;
                if (kind === "material") data.quantity = Number(data.quantity);
                this.workReport.saveStatus = "saving";
                const result = await this.reportRequest(`${kind}/update`, {
                    report_id: this.reportActiveId(), row_id: line.id, data,
                    expected: this._reportRowBaseline.get(key),
                });
                this._reportRowBaseline.set(key, { ...result.line });
                for (const field of Object.keys(data)) {
                    if (String(line[field]) === String(data[field])) line[field] = result.line[field];
                }
                this._reportExtraSaved.set(key, version);
            }
        })();
        this._reportExtraPromises.set(key, promise);
        try { await promise; this.workReport.saveStatus = "saved"; return true; }
        catch (error) { this.workReport.saveStatus = "error"; this.reportError(error); return false; }
        finally { if (this._reportExtraPromises.get(key) === promise) this._reportExtraPromises.delete(key); }
    },

    async reportAddExtra(kind) {
        if (this.workReport.loading || !this.reportActiveId()) return;
        const draft = kind === "material" ? this.workReport.newMaterial : this.workReport.newDelivery;
        const data = { ...draft };
        if (kind === "material") {
            data.quantity = Number(data.quantity);
            if (!data.code.trim() || !(data.quantity > 0)) {
                this.workReport.error = "Indica el SKU y una cantidad positiva."; return;
            }
        } else if (!data.number.trim()) {
            this.workReport.error = "Indica el número de albarán."; return;
        }
        if (!(await this.reportFlushAll())) return;
        this.workReport.loading = true;
        this.workReport.error = "";
        try {
            const result = await this.reportRequest(`${kind}/add`, {
                report_id: this.reportActiveId(), data,
            });
            this._reportRowBaseline.set(`${kind}:${result.line.id}`, { ...result.line });
            if (kind === "material") {
                this.workReport.materialLines.push({ ...result.line });
                this.workReport.newMaterial = { ...EMPTY_MATERIAL };
            } else {
                this.workReport.deliveryLines.push({ ...result.line });
                this.workReport.newDelivery = { ...EMPTY_DELIVERY };
            }
        } catch (error) { this.reportError(error); }
        finally { this.workReport.loading = false; }
    },

    async reportRemoveExtra(kind, line) {
        if (this.workReport.loading || !this.reportActiveId()) return;
        const key = `${kind}:${line.id}`;
        this.workReport.error = "";
        this.workReport.loading = true;
        try {
            if (this._reportExtraTimers.has(key)) clearTimeout(this._reportExtraTimers.get(key));
            this._reportExtraTimers.delete(key);
            if (this._reportExtraPromises.has(key)) await this._reportExtraPromises.get(key);
            await this.reportRequest(`${kind}/delete`, { report_id: this.reportActiveId(), row_id: line.id, expected: this._reportRowBaseline.get(key) });
            if (kind === "material") this.workReport.materialLines = this.workReport.materialLines.filter((row) => row.id !== line.id);
            else this.workReport.deliveryLines = this.workReport.deliveryLines.filter((row) => row.id !== line.id);
            this._reportExtraVersions.delete(key);
            this._reportExtraSaved.delete(key);
        } catch (error) { this.reportError(error); }
        finally { this.workReport.loading = false; }
    },

    reportSignatureStart(event) {
        if (event.button !== undefined && event.button !== 0) return;
        const canvas = event.currentTarget;
        const ctx = canvas.getContext("2d");
        if (!ctx) return;
        const bounds = canvas.getBoundingClientRect();
        const x = ((event.clientX - bounds.left) / bounds.width) * canvas.width;
        const y = ((event.clientY - bounds.top) / bounds.height) * canvas.height;
        ctx.lineCap = "round";
        ctx.lineJoin = "round";
        ctx.strokeStyle = "#202a30";
        ctx.lineWidth = 3;
        ctx.beginPath();
        ctx.moveTo(x, y);
        ctx.lineTo(x + 0.01, y + 0.01);
        ctx.stroke();
        canvas.dataset.signed = "1";
        canvas.dataset.drawing = String(event.pointerId);
        canvas.setPointerCapture(event.pointerId);
        event.preventDefault();
    },

    reportSignatureMove(event) {
        const canvas = event.currentTarget;
        if (canvas.dataset.drawing !== String(event.pointerId)) return;
        const bounds = canvas.getBoundingClientRect();
        const x = ((event.clientX - bounds.left) / bounds.width) * canvas.width;
        const y = ((event.clientY - bounds.top) / bounds.height) * canvas.height;
        const ctx = canvas.getContext("2d");
        ctx.lineTo(x, y);
        ctx.stroke();
        event.preventDefault();
    },

    reportSignatureEnd(event) {
        const canvas = event.currentTarget;
        if (canvas.dataset.drawing === String(event.pointerId)) {
            delete canvas.dataset.drawing;
            if (canvas.hasPointerCapture(event.pointerId)) canvas.releasePointerCapture(event.pointerId);
        }
    },

    reportSignatureClear(kind) {
        const canvas = document.getElementById(`o_ep_signature_${kind}`);
        if (canvas) {
            canvas.getContext("2d").clearRect(0, 0, canvas.width, canvas.height);
            canvas.dataset.signed = "";
        }
    },

    async reportSignatureSave(kind, clear = false) {
        if (!this.reportActiveId() || this.workReport.loading || !["operator", "customer"].includes(kind)) return;
        const canvas = document.getElementById(`o_ep_signature_${kind}`);
        if (!clear && !canvas?.dataset.signed) {
            this.workReport.error = "Dibuja la firma antes de guardarla.";
            return;
        }
        if (kind === "customer" && !this.workReport.customerSigner.trim() && !clear) {
            this.workReport.error = "Escribe el nombre de quien firma por el cliente.";
            return;
        }
        this.workReport.error = "";
        this.workReport.loading = true;
        try {
            const image = clear ? null : canvas.toDataURL("image/png").split(",")[1];
            const response = await this.reportRequest("signature", {
                report_id: this.reportActiveId(), kind, image, clear,
                signer: kind === "customer" ? this.workReport.customerSigner : "",
                expected: kind === "customer" ? this._reportSignatureBaseline : this._reportOperatorBaseline,
            });
            this.workReport.report = response.report;
            this.workReport.customerSigner = response.report.customer_signer || "";
            this._reportSignatureBaseline = response.report.customer_signature || "";
            this._reportOperatorBaseline = (response.report.operator_signatures || []).find(r => r.employee_id === this.portalEmployeeId)?.image || "";
            this.reportSignatureClear(kind);
            this.workReport.saveStatus = "saved";
        } catch (error) { this.reportError(error); }
        finally { this.workReport.loading = false; }
    },

    reportHasMySignature() {
        return (this.workReport.report?.operator_signatures || [])
            .some((row) => row.employee_id === this.portalEmployeeId);
    },

});
