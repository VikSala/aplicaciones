/** @odoo-module **/

import { onMounted, onPatched, onWillUnmount, useState } from "@odoo/owl";
import { patch } from "@web/core/utils/patch";
import { rpc } from "@web/core/network/rpc";
import attendanceApp from "@hr_attendance/public_kiosk/public_kiosk_app";

// Campos persistidos en servidor (se guardan en bloque, no en localStorage).
const EMPTY_FORM = {
    vehicle_name: "", work_finished: "",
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
            loading: false, error: "", reports: [],
            query: "", orders: [], step: "pv",
            selectedOrderId: 0, selectedOrderName: "", selectedCustomer: "",
            tasks: [], taskId: 0, type: "individual", draftId: 0,
            report: null, form: { ...EMPTY_FORM }, workLines: [],
            newPartida: "", newDescription: "", saveStatus: "",
            expanded: "", confirmDelete: false,
            editQuery: "", editOrders: [], editTasks: [], editOrderId: 0,
            editOrderName: "", editCustomer: "", editTaskId: 0,
            editType: "individual", participants: [], employeeQuery: "", employeeResults: [],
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
        });
        onPatched(() => this.reportFitMobileViewport());
        onWillUnmount(() => {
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
        const response = await rpc(`/hr_employee_portal/work_report/${route}`, params);
        if (!response || !response.ok) {
            if (response?.code === "unauthorized") {
                this.portalState.error = response.message;
                this.switchDisplay("portal_pin");
            }
            throw new Error(response?.message || "No se pudo completar la operación.");
        }
        return response;
    },

    reportError(error) {
        this.workReport.error = error?.message || "Error de conexión. Inténtalo de nuevo.";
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
        this.workReport.draftId = report.id;
        this.workReport.type = report.report_type;
        this.workReport.form = { ...EMPTY_FORM, ...(report.form || {}) };
        this._reportFormSavedSnapshot = { ...this.workReport.form };
        this.workReport.participants = (report.participants || []).map((item) => ({ ...item }));
        this.workReport.materialLines = (report.materials || []).map((item) => ({ ...item }));
        this.workReport.deliveryLines = (report.deliveries || []).map((item) => ({ ...item }));
        this.workReport.materialEnabled = this.workReport.materialLines.length > 0;
        this.workReport.deliveryEnabled = this.workReport.deliveryLines.length > 0;
        this.workReport.newMaterial = { ...EMPTY_MATERIAL };
        this.workReport.newDelivery = { ...EMPTY_DELIVERY };
        this.workReport.employeeQuery = "";
        this.workReport.employeeResults = [];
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
        if (!this.reportActiveId()) return;
        // Deja completar ambos extremos del segundo tramo antes de guardar.
        if (this.workReport.form.work2_enabled &&
            (!HHMM.test(this.workReport.form.work2_start || "") ||
             !HHMM.test(this.workReport.form.work2_end || ""))) {
            this.workReport.saveStatus = "pending";
            return;
        }
        this._reportFormGeneration++;
        this.workReport.saveStatus = "pending";
        if (this._reportFormTimer) clearTimeout(this._reportFormTimer);
        this._reportFormTimer = setTimeout(() => {
            void this.reportFlushForm().catch((error) => this.reportError(error));
        }, 800);
    },

    reportSetFlag(field, value) {
        const form = this.workReport.form;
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
        if (field === "work2_enabled" && value) return;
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
                        report_id: this.reportActiveId(), details: snapshot,
                    });
                    this.workReport.report = result.report;
                    Object.assign(this._reportFormSavedSnapshot, snapshot);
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
                await this.reportRequest("line/update", {
                    report_id: this.reportActiveId(), line_id: line.id,
                    partida, description,
                });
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

    async portalOpenReports() {
        this.workReport.error = "";
        this.workReport.loading = true;
        try {
            const response = await this.reportRequest("list");
            this.workReport.reports = response.reports;
            this.switchDisplay("reports_home");
        } catch (error) {
            this.reportError(error);
            this.displayNotification(this.workReport.error);
        } finally {
            this.workReport.loading = false;
        }
    },

    kioskReturn() {
        if (["reports_create", "reports_edit"].includes(this.state.active_display)) {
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

    reportStartCreate() {
        this.reportResetShare();
        this.reportResetSaveState();
        Object.assign(this.workReport, {
            error: "", query: "", orders: [], step: "pv", selectedOrderId: 0,
            selectedOrderName: "", selectedCustomer: "", taskId: 0, tasks: [],
            type: "individual", draftId: 0, report: null,
            form: { ...EMPTY_FORM }, workLines: [], newPartida: "", newDescription: "",
            materialLines: [], deliveryLines: [], participants: [], newMaterial: { ...EMPTY_MATERIAL },
            newDelivery: { ...EMPTY_DELIVERY }, materialEnabled: false, deliveryEnabled: false,
            customerSigner: "", employeeQuery: "", employeeResults: [],
            media: [], mediaUploading: false, mediaProgress: 0, mediaFileName: "",
        });
        this.switchDisplay("reports_create");
    },

    async reportSearchOrders(isEdit = false) {
        const query = isEdit ? this.workReport.editQuery : this.workReport.query;
        if (!query || query.trim().length < 2) {
            this.workReport.error = "Escribe al menos dos caracteres del PV.";
            return;
        }
        this.workReport.loading = true;
        this.workReport.error = "";
        try {
            const result = await this.reportRequest("orders", { query });
            if (isEdit) this.workReport.editOrders = result.orders;
            else this.workReport.orders = result.orders;
        } catch (error) {
            this.reportError(error);
        } finally {
            this.workReport.loading = false;
        }
    },

    reportChooseOrder(order, isEdit = false) {
        this.workReport.error = "";
        if (isEdit) {
            this.workReport.editOrderId = order.id;
            this.workReport.editOrderName = order.name;
            this.workReport.editCustomer = order.customer;
            this.workReport.editTaskId = order.tasks.length === 1 ? order.tasks[0].id : 0;
            this.workReport.editTasks = order.tasks;
            this.workReport.editOrders = [];
            this.workReport.editQuery = "";
        } else {
            this.workReport.selectedOrderId = order.id;
            this.workReport.selectedOrderName = order.name;
            this.workReport.selectedCustomer = order.customer;
            this.workReport.tasks = order.tasks;
            this.workReport.taskId = order.tasks.length === 1 ? order.tasks[0].id : 0;
            this.workReport.orders = [];
        }
    },

    reportWizardSteps() {
        const f = this.workReport.form;
        return ["pv", ...(this.workReport.tasks.length > 1 ? ["task"] : []), "type",
            "work_1", "work2_choice", ...(f.work2_enabled ? ["work_2"] : []),
            ...(this.workReport.type === "collective" ? ["participants"] : []),
            "vehicle", "finished", "travel_choice",
            ...(f.travel1_enabled ? ["travel_1", "travel2_choice"] : []),
            ...(f.travel1_enabled && f.travel2_enabled ? ["travel_2"] : []),
            "work_lines", "materials_choice",
            ...(this.workReport.materialEnabled ? ["materials"] : []),
            "deliveries_choice", ...(this.workReport.deliveryEnabled ? ["deliveries"] : []),
            "observations", "signatures", "media", "finish"];
    },

    reportWizardIndex() {
        return Math.max(1, this.reportWizardSteps().indexOf(this.workReport.step) + 1);
    },

    reportWizardPercent() {
        const steps = this.reportWizardSteps();
        return `${Math.round((this.reportWizardIndex() / steps.length) * 100)}%`;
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

    async reportEnsureDraft() {
        const payload = {
            order_id: this.workReport.selectedOrderId,
            task_id: this.workReport.taskId,
            report_type: this.workReport.type,
            ...(!this.workReport.draftId ? {
                work1_start: this.workReport.form.work1_start,
                work1_end: this.workReport.form.work1_end,
            } : {}),
        };
        const result = this.workReport.draftId
            ? await this.reportRequest("update", { report_id: this.workReport.draftId, ...payload })
            : await this.reportRequest("create", payload);
        if (!this.workReport.draftId) this.reportLoadData(result.report);
        else this.workReport.report = result.report;
        this.workReport.participants = (result.report.participants || []).map((item) => ({ ...item }));
        return true;
    },

    async reportNext() {
        if (this.workReport.loading || this.workReport.mediaUploading) return;
        this.workReport.error = "";
        const step = this.workReport.step;
        if (step === "pv" && !this.workReport.selectedOrderId) {
            this.workReport.error = "Selecciona un PV de la lista antes de continuar.";
            return;
        }
        if (step === "task" && !this.workReport.taskId) {
            this.workReport.error = "Selecciona la tarea del trabajo.";
            return;
        }
        if (step === "work_1" && !this.reportRequireWorkHours()) return;
        if (step === "work_2" && !this.reportRequireWorkHours(true)) return;
        if (step === "materials" && this.reportHasUnadded("material")) {
            this.workReport.error = "Pulsa «Añadir material» antes de continuar.";
            return;
        }
        if (step === "deliveries" && this.reportHasUnadded("delivery")) {
            this.workReport.error = "Pulsa «Añadir albarán» antes de continuar.";
            return;
        }
        if (step === "work_lines" && (this.workReport.newPartida.trim() || this.workReport.newDescription.trim())) {
            this.workReport.error = "Pulsa «Añadir trabajo» para guardar la descripción antes de continuar.";
            return;
        }
        if (!this.reportValidateTimes()) return;
        this.workReport.loading = true;
        try {
            if (step === "pv") {
                if (this.workReport.tasks.length > 1) {
                    this.workReport.step = "task";
                    return;
                }
                if (!this.workReport.taskId) throw new Error("Este PV no tiene una tarea válida.");
                this.workReport.step = "type";
                return;
            }
            if (step === "task") {
                this.workReport.step = "type";
                return;
            }
            if (step === "type") {
                this.workReport.step = "work_1";
                return;
            }
            if (step === "work_1") await this.reportEnsureDraft();
            if (step === "work2_choice" && this.workReport.form.work2_enabled) {
                this.workReport.step = "work_2";
                return;
            }
            if (this.reportActiveId() && !(await this.reportFlushAll())) return;
            const steps = this.reportWizardSteps();
            const next = steps[steps.indexOf(step) + 1];
            if (next) this.workReport.step = next;
        } catch (error) {
            this.reportError(error);
        } finally {
            this.workReport.loading = false;
        }
    },

    async reportSetType(type) {
        if (this.workReport.loading || !["individual", "collective"].includes(type)) return;
        this.workReport.type = type;
        if (!this.workReport.draftId) return;
        this.workReport.loading = true;
        try {
            await this.reportEnsureDraft();
        } catch (error) {
            this.reportError(error);
        } finally {
            this.workReport.loading = false;
        }
    },

    async reportPrevious() {
        if (this.workReport.loading || this.workReport.mediaUploading) return;
        this.workReport.error = "";
        const steps = this.reportWizardSteps();
        const i = steps.indexOf(this.workReport.step);
        if (i <= 0) {
            await this.reportBackToList();
            return;
        }
        if (this.reportActiveId() && !(await this.reportFlushAll())) return;
        this.workReport.step = steps[i - 1];
    },

    async reportFinishWizard() {
        if (this.workReport.loading || this.workReport.mediaUploading || !this.reportActiveId()) return;
        if (!(await this.reportFlushAll())) return;
        await this.reportEdit(this.reportActiveId());
    },

    async reportEdit(reportId) {
        if (this.workReport.mediaUploading) return;
        this.workReport.loading = true;
        this.workReport.error = "";
        try {
            const response = await this.reportRequest("get", { report_id: reportId });
            const report = response.report;
            this.reportLoadData(report);
            Object.assign(this.workReport, {
                editOrderId: report.order_id,
                editOrderName: report.pv,
                editCustomer: report.customer,
                editTasks: response.tasks,
                editTaskId: report.task_id,
                editType: report.report_type,
                editOrders: [], editQuery: "", expanded: "", confirmDelete: false,
            });
            this.switchDisplay("reports_edit");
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
        this.workReport.error = "";
        if (!this.workReport.editOrderId || !this.workReport.editTaskId) {
            this.workReport.error = "Selecciona un PV y una tarea para guardar.";
            return false;
        }
        if (!(await this.reportFlushAll())) return false;
        this.workReport.loading = true;
        try {
            const result = await this.reportRequest("update", {
                report_id: this.workReport.report.id,
                order_id: this.workReport.editOrderId,
                task_id: this.workReport.editTaskId,
                report_type: this.workReport.editType,
            });
            this.workReport.report = result.report;
            this.workReport.participants = (result.report.participants || []).map((row) => ({ ...row }));
            this.workReport.expanded = "";
            this.workReport.saveStatus = "saved";
            return true;
        } catch (error) {
            this.reportError(error);
            return false;
        } finally {
            this.workReport.loading = false;
        }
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
                report_id: this.reportActiveId(), line_id: line.id,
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

    reportAskDelete() {
        if (!this.workReport.loading && this.workReport.report) {
            this.reportResetShare();
            this.workReport.error = "";
            this.workReport.confirmDelete = true;
        }
    },
    reportCancelDelete() {
        this.workReport.confirmDelete = false;
    },
    async reportDelete() {
        if (this.workReport.loading || !this.workReport.confirmDelete || !this.workReport.report) return;
        this.workReport.loading = true;
        this.workReport.error = "";
        try {
            await this.reportRequest("delete", { report_id: this.workReport.report.id });
            this.reportResetSaveState();
            this.workReport.confirmDelete = false;
            this.workReport.report = null;
            this.workReport.draftId = 0;
            await this.portalOpenReports();
        } catch (error) {
            this.reportError(error);
        } finally {
            this.workReport.loading = false;
        }
    },

    async reportRefreshShared() {
        if (this.workReport.loading || !this.reportActiveId()) return;
        if (this.reportHasUnadded("material") || this.reportHasUnadded("delivery") ||
            this.workReport.newPartida.trim() || this.workReport.newDescription.trim()) {
            this.workReport.error = "Primero añade las líneas que estás escribiendo antes de actualizar.";
            return;
        }
        if (!(await this.reportFlushAll())) return;
        await this.reportEdit(this.reportActiveId());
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

    reportIsOwner() {
        return Boolean(this.workReport.report && this.workReport.report.owner_id === this.portalEmployeeId);
    },

    reportHasUnadded(kind) {
        const row = kind === "material" ? this.workReport.newMaterial : this.workReport.newDelivery;
        const empty = kind === "material" ? EMPTY_MATERIAL : EMPTY_DELIVERY;
        return Object.keys(empty).some((key) => String(row[key] ?? "") !== String(empty[key] ?? ""));
    },

    async reportFindEmployees() {
        this.workReport.error = "";
        const query = this.workReport.employeeQuery.trim();
        if (query.length < 2) {
            this.workReport.error = "Escribe al menos dos caracteres del nombre.";
            return;
        }
        try {
            const result = await this.reportRequest("employees", { query });
            this.workReport.employeeResults = result.employees;
        } catch (error) { this.reportError(error); }
    },

    async reportToggleParticipant(person) {
        if (this.workReport.loading || !this.reportIsOwner() || this.workReport.type !== "collective") return;
        const exists = this.workReport.participants.some((item) => item.id === person.id);
        if (exists && person.id === this.portalEmployeeId) return;
        const ids = this.workReport.participants.filter((item) => item.id !== person.id).map((item) => item.id);
        if (!exists) ids.push(person.id);
        this.workReport.loading = true;
        this.workReport.error = "";
        try {
            const response = await this.reportRequest("participants", {
                report_id: this.reportActiveId(), participant_ids: ids,
            });
            this.workReport.report = response.report;
            this.workReport.participants = (response.report.participants || []).map((row) => ({ ...row }));
            this.workReport.employeeResults = [];
            this.workReport.employeeQuery = "";
        } catch (error) { this.reportError(error); }
        finally { this.workReport.loading = false; }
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
                await this.reportRequest(`${kind}/update`, {
                    report_id: this.reportActiveId(), row_id: line.id, data,
                });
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
            await this.reportRequest(`${kind}/delete`, { report_id: this.reportActiveId(), row_id: line.id });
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
            });
            this.workReport.report = response.report;
            this.workReport.customerSigner = response.report.customer_signer || "";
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
