"""Partes diarios, cierre nocturno y archivo PDF/horas de la fase 6."""

import logging
import base64
import re
from datetime import date, datetime, time, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

from odoo import api, fields, models, _
from odoo.exceptions import ValidationError, UserError
from odoo.osv import expression

from .settings import configured_close_time

MADRID_TZ = ZoneInfo("Europe/Madrid")
HHMM = re.compile(r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")
_logger = logging.getLogger(__name__)


def work_date_from_utc(utc_datetime):
    """Business date in Madrid, including DST; naive Odoo datetimes are UTC."""
    if utc_datetime.tzinfo is None:
        utc_datetime = utc_datetime.replace(tzinfo=timezone.utc)
    return utc_datetime.astimezone(MADRID_TZ).date()


def current_work_date():
    return work_date_from_utc(datetime.now(timezone.utc))


def close_deadline_utc(work_date, close_time="00:00"):
    """UTC naïf para almacenar en Odoo. DST ambiguo: segundo instante.

    En la transición de primavera una hora local puede no existir:
    se avanza al primer minuto válido posterior.
    """
    work_date = fields.Date.to_date(work_date)
    if close_time == "00:00":
        work_date += timedelta(days=1)
    hour, minute = (int(value) for value in close_time.split(":"))
    naive = datetime.combine(work_date, time(hour, minute))
    # fold=1 mantiene el cierre posterior si la hora se repite en otoño.
    for _ in range(181):
        candidate = naive.replace(tzinfo=MADRID_TZ, fold=1)
        utc = candidate.astimezone(timezone.utc)
        if utc.astimezone(MADRID_TZ).replace(tzinfo=None) == naive:
            return utc.replace(tzinfo=None)
        naive += timedelta(minutes=1)
    raise ValueError("No se pudo determinar la hora de cierre de Madrid.")


def closure_retry_delay(attempt_number):
    """Retry failed closures after 5, 10, 20, 40, 80 and 120 minutes."""
    return min(120, 5 * 2 ** min(max(attempt_number - 1, 0), 5))


def valid_work_hours(work1_start, work1_end, work2_enabled=False,
                     work2_start=False, work2_end=False, *,
                     travel1_enabled=False, travel1_depart=False, travel1_arrive=False,
                     travel2_enabled=False, travel2_depart=False, travel2_arrive=False):
    """Horas imputables: unión de trabajo y desplazamientos activos del mismo día.

    Los intervalos de trabajo no pueden solaparse entre sí; los viajes sí
    pueden coincidir con otros intervalos, sin duplicar minutos.
    No se incluyen fichajes ni pausas sin actividad registrada.
    """
    def to_minutes(value):
        if not value or not isinstance(value, str) or not HHMM.fullmatch(value):
            raise ValidationError(_("Debes indicar un inicio y un fin de trabajo válidos (HH:MM)."))
        hour, minute = map(int, value.split(":"))
        return 60 * hour + minute

    intervals = [(to_minutes(work1_start), to_minutes(work1_end))]
    if work2_enabled:
        intervals.append((to_minutes(work2_start), to_minutes(work2_end)))
    for first, last in intervals:
        if last <= first:
            raise ValidationError(_("La hora de fin debe ser posterior al inicio, en el mismo día."))
    if len(intervals) == 2:
        (start1, end1), (start2, end2) = intervals
        if max(start1, start2) < min(end1, end2):
            raise ValidationError(_("Los dos intervalos de trabajo no pueden solaparse."))
    for enabled, depart, arrive in (
        (travel1_enabled, travel1_depart, travel1_arrive),
        (travel2_enabled, travel2_depart, travel2_arrive),
    ):
        if enabled:
            intervals.append(valid_travel_interval(depart, arrive))
    merged = []
    for first, last in sorted(intervals):
        if merged and first <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], last))
        else:
            merged.append((first, last))
    return sum(last - first for first, last in merged) / 60.0


def valid_travel_interval(depart, arrive):
    """Valida un desplazamiento completo y devuelve minutos desde medianoche."""
    if not all(isinstance(value, str) and HHMM.fullmatch(value) for value in (depart, arrive)):
        raise ValidationError(_("Completa las horas de salida y llegada del desplazamiento (HH:MM)."))
    first, last = (60 * int(value[:2]) + int(value[3:]) for value in (depart, arrive))
    if last <= first:
        raise ValidationError(_("La llegada del desplazamiento debe ser posterior a la salida, en el mismo día."))
    return first, last


@lru_cache(maxsize=1)
def _optima_report_logo_data_uri():
    """Logo del portal incrustado en el documento, sin consultas HTTP a Odoo."""
    filename = Path(__file__).resolve().parent.parent / "static" / "src" / "img" / "optima_logo_report.png"
    return "data:image/png;base64," + base64.b64encode(filename.read_bytes()).decode("ascii")


REPORT_CONTENT_FIELDS = (
    "vehicle_id", "vehicle_name", "work_finished", "travel1_enabled", "travel1_depart", "travel1_arrive",
    "travel1_from", "travel1_to", "travel2_enabled", "travel2_depart", "travel2_arrive",
    "travel2_from", "travel2_to", "work1_start", "work1_end", "work2_enabled", "work2_start",
    "work2_end", "work_line_ids", "material_ids", "delivery_ids", "signature_ids", "media_ids",
    "reviewed_by_id", "review_date", "customer_signer", "customer_signature", "observations",
    "draft_partida", "draft_description",
)


class EmployeeWorkReport(models.Model):
    _name = "employee.work.report"
    _description = "Parte de trabajo diario"
    _order = "work_date desc, id desc"
    _rec_name = "name"

    name = fields.Char(string="Número de parte", required=True, copy=False,
                       readonly=True, default="Nuevo")
    employee_id = fields.Many2one("hr.employee", string="Responsable", required=True,
                                  ondelete="restrict", index=True)
    participant_ids = fields.Many2many(
        "hr.employee", "employee_work_report_participant_rel", "report_id", "employee_id",
        string="Operarios participantes",
    )
    order_id = fields.Many2one("sale.order", string="PV / Pedido de venta", required=True,
                               ondelete="restrict", index=True)
    task_id = fields.Many2one("project.task", string="Tarea asociada", required=True,
                              ondelete="restrict", index=True)
    customer_id = fields.Many2one(
        "res.partner", string="Cliente", related="order_id.partner_id", store=True, readonly=True
    )
    work_date = fields.Date(string="Fecha del trabajo", required=True, index=True,
                            default=current_work_date)
    report_type = fields.Selection(
        [("individual", "Individual"), ("collective", "Colectivo")],
        string="Modalidad", required=True, default="individual",
    )
    state = fields.Selection(
        [("draft", "Borrador"), ("closed", "Cerrado")],
        string="Estado", required=True, default="draft", copy=False, index=True,
    )
    assignment_managed = fields.Boolean(default=False, copy=False, index=True)
    has_user_changes = fields.Boolean(default=False, copy=False, readonly=True)
    questionnaire_completed = fields.Boolean(string="Cuestionario inicial completado", default=False, copy=False, readonly=True)
    reset_version = fields.Integer(default=0, copy=False, readonly=True)
    revision = fields.Integer(default=0, copy=False, readonly=True)
    portal_created = fields.Boolean(string="Creado desde portal", default=False, copy=False)
    deadline_at = fields.Datetime(
        string="Límite de edición (UTC)", readonly=True, copy=False, index=True,
        help="Se fija al crear el parte; los cambios de ajustes no afectan a borradores anteriores.",
    )
    media_ids = fields.One2many(
        "employee.work.report.media", "report_id", string="Adjuntos multimedia", readonly=True, copy=False,
    )

    # Fase 5: estado y trazabilidad del cierre.
    closed_at = fields.Datetime(string="Cerrado el", readonly=True, copy=False)
    close_status = fields.Selection(
        [("pending", "Pendiente"), ("success", "Cerrado"), ("error", "Error al cerrar")],
        string="Resultado del cierre", default="pending", required=True,
        readonly=True, copy=False, index=True,
    )
    close_attempts = fields.Integer(string="Intentos de cierre", default=0, readonly=True, copy=False)
    last_close_attempt_at = fields.Datetime(string="Último intento", readonly=True, copy=False)
    close_next_retry_at = fields.Datetime(string="Próximo intento", readonly=True, copy=False)
    close_error = fields.Text(string="Último error de cierre", readonly=True, copy=False)

    # Integración de fase 6. Por defecto, los partes YA cerrados antes de la
    # actualización no se importan retroactivamente: podrían tener horas
    # imputadas manualmente. Una acción de responsable permite habilitarlos.
    integration_enabled = fields.Boolean(string="Integrar automáticamente", default=False, copy=False)
    integration_status = fields.Selection(
        [("pending", "Pendiente"), ("success", "Completado"), ("error", "Error"),
         ("incomplete", "Sin horarios válidos")],
        string="Integración", default="pending", required=True, readonly=True,
        copy=False, index=True,
    )
    integration_attempts = fields.Integer(string="Intentos de integración", readonly=True, copy=False)
    integration_last_attempt_at = fields.Datetime(string="Último intento de integración", readonly=True, copy=False)
    integration_next_retry_at = fields.Datetime(string="Próximo reintento de integración", readonly=True, copy=False)
    integration_error = fields.Text(string="Error de integración", readonly=True, copy=False)
    integrated_at = fields.Datetime(string="Integrado el", readonly=True, copy=False)
    pdf_attachment_id = fields.Many2one("ir.attachment", string="PDF archivado", readonly=True, copy=False,
                                         ondelete="set null")
    timesheet_ids = fields.One2many("account.analytic.line", "work_report_id", string="Partes de horas generados",
                                    readonly=True)

    # Sección Datos generales. La fecha y cliente vienen del PV / servidor.
    vehicle_id = fields.Many2one("fleet.vehicle", string="Vehículo de flota", ondelete="set null", index=True)
    vehicle_name = fields.Char(string="Vehículo (identificación histórica)")
    vehicle_company_id = fields.Many2one("res.company", related="order_id.company_id")
    vehicle_registered_state_id = fields.Integer(compute="_compute_vehicle_registered_state")
    work_finished = fields.Selection(
        [("yes", "Sí"), ("no", "No")], string="Trabajo finalizado",
    )

    # Los desplazamientos son opcionales e independientes del fichaje de asistencia.
    travel1_enabled = fields.Boolean(string="Ha habido desplazamiento 1")
    travel1_depart = fields.Char(string="Salida 1", size=5)
    travel1_arrive = fields.Char(string="Llegada 1", size=5)
    travel1_from = fields.Char(string="Ubicación 1")
    travel1_to = fields.Char(string="Destino 1")
    travel2_enabled = fields.Boolean(string="Ha habido desplazamiento 2")
    travel2_depart = fields.Char(string="Salida 2", size=5)
    travel2_arrive = fields.Char(string="Llegada 2", size=5)
    travel2_from = fields.Char(string="Ubicación 2")
    travel2_to = fields.Char(string="Destino 2")

    work1_start = fields.Char(string="Inicio 1", size=5)
    work1_end = fields.Char(string="Fin 1", size=5)
    work2_enabled = fields.Boolean(string="Segundo intervalo de trabajo")
    work2_start = fields.Char(string="Inicio 2", size=5)
    work2_end = fields.Char(string="Fin 2", size=5)
    work_line_ids = fields.One2many(
        "employee.work.report.line", "report_id", string="Trabajos realizados", copy=True,
    )
    material_ids = fields.One2many("employee.work.report.material", "report_id", string="Materiales instalados")
    delivery_ids = fields.One2many("employee.work.report.delivery", "report_id", string="Albaranes asociados")
    signature_ids = fields.One2many("employee.work.report.signature", "report_id", string="Firmas de operarios")
    reviewed_by_id = fields.Many2one("res.users", string="Revisado por", readonly=False)
    review_date = fields.Date(string="Fecha de revisión")
    customer_signer = fields.Char(string="Nombre de quien firma por el cliente")
    customer_signature = fields.Binary(string="Conformidad del cliente", attachment=True, copy=False)
    observations = fields.Text(string="Observaciones")
    # Edición interrumpida de una partida: se conserva antes de pulsar «Añadir».
    draft_partida = fields.Char(string="Partida sin añadir", size=80)
    draft_description = fields.Text(string="Trabajo sin añadir")

    def _actual_deadline(self):
        """Los borradores previos a esta actualización mantienen las 00:00."""
        self.ensure_one()
        return self.deadline_at or close_deadline_utc(self.work_date, "00:00")

    def _portal_editable(self):
        self.ensure_one()
        return (self.state == "draft" and self.work_date == current_work_date()
                and fields.Datetime.now() < self._actual_deadline())

    def _hours_from_intervals(self):
        self.ensure_one()
        return valid_work_hours(
            self.work1_start, self.work1_end, self.work2_enabled,
            self.work2_start, self.work2_end,
            travel1_enabled=self.travel1_enabled,
            travel1_depart=self.travel1_depart, travel1_arrive=self.travel1_arrive,
            travel2_enabled=self.travel2_enabled,
            travel2_depart=self.travel2_depart, travel2_arrive=self.travel2_arrive,
        )

    def _compute_vehicle_registered_state(self):
        registered = self.env.ref("fleet.fleet_vehicle_state_registered", raise_if_not_found=False)
        for report in self:
            report.vehicle_registered_state_id = registered.id if registered else 0

    @api.model
    def _registered_vehicle_domain(self, company):
        registered = self.env.ref("fleet.fleet_vehicle_state_registered", raise_if_not_found=False)
        if not registered or not company:
            return [("id", "=", False)]
        return [("active", "=", True), ("state_id", "=", registered.id),
                ("company_id", "in", [False, company.id])]

    @api.model
    def _fleet_vehicle_label(self, vehicle):
        return "%s — %s" % (vehicle.license_plate or _("Sin matrícula"), vehicle.model_id.display_name)

    @api.model
    def _fleet_vehicle_values(self, vehicle_id, company):
        if not vehicle_id:
            return {"vehicle_id": False, "vehicle_name": False}
        if type(vehicle_id) is not int or not 0 < vehicle_id <= 2147483647:
            raise ValidationError(_("El vehículo seleccionado no es válido."))
        vehicle = self.env["fleet.vehicle"].sudo().search(
            self._registered_vehicle_domain(company) + [("id", "=", vehicle_id)], limit=1)
        if not vehicle:
            raise ValidationError(_("El vehículo no está registrado, activo o disponible en la compañía del parte."))
        return {"vehicle_id": vehicle.id, "vehicle_name": self._fleet_vehicle_label(vehicle)}

    def _portal_vehicle_value(self):
        self.ensure_one()
        # Un valor histórico sin vínculo nunca se transforma por coincidencia de texto.
        return str(self.vehicle_id.id) if self.vehicle_id else ("legacy" if self.vehicle_name else "")

    def _portal_vehicle_options(self):
        self.ensure_one()
        vehicles = self.env["fleet.vehicle"].sudo().search(
            self._registered_vehicle_domain(self.order_id.company_id), order="license_plate, id")
        options = [{"id": str(v.id), "name": self._fleet_vehicle_label(v)} for v in vehicles]
        current = self._portal_vehicle_value()
        if current and not any(option["id"] == current for option in options):
            # Permitir ver/conservar el valor previo aunque el vehículo se archive,
            # cambie de estado o proceda de una versión anterior. No es una nueva alta.
            options.insert(0, {"id": current, "name": "%s (%s)" % (
                self.vehicle_name or _("Vehículo anterior"), _("selección anterior")), "historical": True})
        return options

    def _lock_for_edit(self):
        self.ensure_one()
        self.env.cr.execute("SELECT id FROM employee_work_report WHERE id = %s FOR UPDATE", (self.id,))
        exists = bool(self.env.cr.fetchone())
        self.invalidate_recordset()
        return exists

    def _touch_content(self, employee):
        """Solo se llama tras una modificación autenticada mediante PIN."""
        self.ensure_one()
        if employee not in self.participant_ids:
            raise ValidationError(_("El empleado ya no participa en el parte."))
        self.write({"has_user_changes": True, "revision": self.revision + 1,
                    "last_editor_id": employee.id})

    def _has_content(self):
        self.ensure_one()
        return bool(self.has_user_changes or any(self[key] for key in REPORT_CONTENT_FIELDS))

    def _complete_questionnaire(self):
        """El asistente pertenece al parte compartido, no al dispositivo."""
        self.ensure_one()
        if not self.questionnaire_completed:
            self._hours_from_intervals()
            self.write({"questionnaire_completed": True, "revision": self.revision + 1})

    def _reset_content(self, employee=None):
        self.ensure_one()
        self.media_ids.unlink()
        self.write({**{key: [(5, 0, 0)] if self._fields[key].type == "one2many" else False
                       for key in REPORT_CONTENT_FIELDS if key != "media_ids"},
                    "last_editor_id": employee.id if employee else False,
                    "questionnaire_completed": False,
                    "reset_version": self.reset_version + 1,
                    "revision": self.revision + 1, "has_user_changes": True})

    def _ensure_timesheets(self):
        """Una línea por participante; idempotente incluso ante reintentos."""
        self.ensure_one()
        if not self.task_id.project_id:
            raise ValidationError(_("La tarea del PV no tiene proyecto asociado."))
        project = self.task_id.project_id
        if "allow_timesheets" in project._fields and not project.allow_timesheets:
            raise ValidationError(_("El proyecto de la tarea no permite registrar partes de horas."))
        hours = self._hours_from_intervals()
        employees = self.participant_ids
        if not employees or self.employee_id not in employees:
            raise ValidationError(_("Faltan los operarios del parte."))
        analytic = self.env["account.analytic.line"].sudo()
        for employee in employees.sorted("id"):
            exists = analytic.search([
                ("work_report_id", "=", self.id), ("employee_id", "=", employee.id),
            ], limit=1)
            if exists:
                continue
            analytic.create({
                "name": _("Parte de trabajo %s - %s") % (self.name, self.order_id.name),
                "date": self.work_date,
                "employee_id": employee.id,
                "project_id": project.id,
                "task_id": self.task_id.id,
                "unit_amount": hours,
                "work_report_id": self.id,
            })

    def _report_logo_data_uri(self):
        """Imagen de la cabecera compartida con el portal del empleado."""
        return _optima_report_logo_data_uri()

    def _pdf_bytes(self):
        """Misma plantilla QWeb para vista previa, impresión y adjunto."""
        self.ensure_one()
        service = self.env["ir.actions.report"].sudo()
        content, _ = service._render_qweb_pdf(
            "hr_employee_work_report.action_report_employee_work_report", res_ids=[self.id]
        )
        if not content or not content.startswith(b"%PDF"):
            raise UserError(_("Odoo no ha generado un PDF válido para el parte %s.") % self.name)
        return content

    def _ensure_pdf_attachment(self):
        self.ensure_one()
        attached = self.pdf_attachment_id.exists()
        if attached and attached.res_model == "project.task" and attached.res_id == self.task_id.id:
            return attached
        content = self._pdf_bytes()
        filename = ("Parte_%s_%s.pdf" % (self.order_id.name, self.name)).replace("/", "-")
        attachment = self.env["ir.attachment"].sudo().create({
            "name": filename,
            "type": "binary",
            "datas": base64.b64encode(content),
            "mimetype": "application/pdf",
            "res_model": "project.task",
            "res_id": self.task_id.id,
        })
        self.write({"pdf_attachment_id": attachment.id})
        return attachment

    @api.model
    def _cron_close_expired_reports(self):
        """Cierra borradores vencidos e integra los cerrados pendientes.

        SKIP LOCKED + claves únicas + puntos de guardado = procesos reintentables
        sin crear dos PDF ni dos imputaciones de un participante.
        """
        now = fields.Datetime.now()  # UTC sin tz, formato Odoo
        today = current_work_date()  # Corte local Europe/Madrid
        self.env.cr.execute("""
            SELECT id FROM employee_work_report
             WHERE state = 'draft'
               AND ((deadline_at IS NOT NULL AND deadline_at <= %s)
                    OR (deadline_at IS NULL AND work_date < %s))
               AND (close_next_retry_at IS NULL OR close_next_retry_at <= %s)
             ORDER BY work_date, id FOR UPDATE SKIP LOCKED LIMIT %s
        """, (now, today, now, 100))
        ids = [row[0] for row in self.env.cr.fetchall()]
        closed = errors = 0
        for report in self.sudo().browse(ids).exists():
            if report.state != "draft" or report._portal_editable():
                continue
            attempts = report.close_attempts + 1
            try:
                with self.env.cr.savepoint():
                    # No cerrar como correcto un parte antiguo incompleto: sin
                    # intervalos nunca se podrían generar sus líneas de horas.
                    incomplete = False
                    try:
                        report._hours_from_intervals()
                    except ValidationError as exc:
                        incomplete = str(exc)
                    report.write({
                        "state": "closed", "closed_at": fields.Datetime.now(),
                        "close_status": "error" if incomplete else "success", "close_attempts": attempts,
                        "last_close_attempt_at": fields.Datetime.now(),
                        "close_next_retry_at": False, "close_error": incomplete or False,
                        "integration_enabled": True,
                    })
                closed += 1
            except Exception as exc:
                errors += 1
                _logger.exception("Fallo al cerrar parte ID %s", report.id)
                try:
                    with self.env.cr.savepoint():
                        report.write({
                            "close_status": "error", "close_attempts": attempts,
                            "last_close_attempt_at": fields.Datetime.now(),
                            "close_next_retry_at": fields.Datetime.now() + timedelta(
                                minutes=closure_retry_delay(attempts)),
                            "close_error": "%s: %s" % (type(exc).__name__, str(exc)[:450]),
                        })
                except Exception:
                    _logger.exception("No se pudo guardar error de cierre del parte ID %s", report.id)

        # Documenta solo cierres nuevos o partes que un responsable haya puesto
        # explícitamente en la cola. Los cerrados preexistentes no se importan
        # automáticamente tras la actualización del módulo.
        self.env.cr.execute("""
            SELECT id FROM employee_work_report
             WHERE state = 'closed' AND integration_enabled = true
               AND integration_status IN ('pending', 'error')
               AND (integration_next_retry_at IS NULL OR integration_next_retry_at <= %s)
             ORDER BY work_date, id FOR UPDATE SKIP LOCKED LIMIT %s
        """, (now, 20))
        integration_ids = [row[0] for row in self.env.cr.fetchall()]
        integrated = integration_errors = 0
        for report in self.sudo().browse(integration_ids).exists():
            attempts = report.integration_attempts + 1
            problems = []
            incomplete_hours = False
            # La generación documental y la imputación de horas se procesan
            # por separado: un fallo en horas no elimina el PDF archivado.
            try:
                with self.env.cr.savepoint():
                    report._ensure_pdf_attachment()
            except Exception as exc:
                problems.append("PDF: %s: %s" % (type(exc).__name__, str(exc)[:260]))
                _logger.exception("Fallo en PDF del parte %s", report.id)
            try:
                with self.env.cr.savepoint():
                    try:
                        report._hours_from_intervals()
                    except ValidationError as exc:
                        # Parte cerrado incompleto: archivar PDF/multimedia sin inventar horas.
                        incomplete_hours = str(exc)
                    else:
                        report._ensure_timesheets()
            except Exception as exc:
                problems.append("Horas: %s: %s" % (type(exc).__name__, str(exc)[:260]))
                _logger.exception("Fallo en horas del parte %s", report.id)
            try:
                with self.env.cr.savepoint():
                    if problems:
                        integration_errors += 1
                        report.write({
                            "integration_status": "error", "integration_attempts": attempts,
                            "integration_last_attempt_at": fields.Datetime.now(),
                            "integration_next_retry_at": fields.Datetime.now() + timedelta(
                                minutes=closure_retry_delay(attempts)),
                            "integration_error": "\n".join(problems),
                        })
                    else:
                        integrated += 1
                        report.write({
                            "integration_status": "incomplete" if incomplete_hours else "success", "integration_attempts": attempts,
                            "integration_last_attempt_at": fields.Datetime.now(),
                            "integration_next_retry_at": False, "integration_error": incomplete_hours or False,
                            "integrated_at": fields.Datetime.now(),
                        })
            except Exception:
                _logger.exception("No se pudo registrar el resultado de integración del parte %s", report.id)
        if ids or integration_ids:
            _logger.info(
                "Cierre/Integración %s: cerrados=%s errores_cierre=%s integrados=%s errores_integración=%s",
                today, closed, errors, integrated, integration_errors,
            )
        return {"closed": closed, "closure_errors": errors, "integrated": integrated,
                "integration_errors": integration_errors}

    def action_queue_integration(self):
        """Acción explícita para cerrados anteriores y reintentos manuales."""
        if not (self.env.user.has_group("hr_attendance.group_hr_attendance_manager")
                or self.env.user.has_group("project.group_project_manager")):
            raise UserError(_("No tienes permisos para procesar estos partes."))
        for report in self:
            if report.state != "closed":
                raise UserError(_("El parte %s aún no está cerrado.") % report.name)
        self.write({
            "integration_enabled": True, "integration_status": "pending",
            "integration_next_retry_at": False, "integration_error": False,
        })
        return True

    @api.constrains("report_type", "employee_id", "participant_ids")
    def _check_participants(self):
        for report in self:
            if report.employee_id not in report.participant_ids:
                raise ValidationError(_("El responsable debe participar en el parte."))
            if report.report_type == "individual" and len(report.participant_ids) != 1:
                raise ValidationError(_("Los partes individuales solo pueden incluir al responsable."))

    @api.constrains(
        "travel1_depart", "travel1_arrive", "travel2_depart", "travel2_arrive",
        "work1_start", "work1_end", "work2_start", "work2_end",
    )
    def _check_hhmm(self):
        time_fields = (
            "travel1_depart", "travel1_arrive", "travel2_depart", "travel2_arrive",
            "work1_start", "work1_end", "work2_start", "work2_end",
        )
        for rec in self:
            for field_name in time_fields:
                val = rec[field_name]
                if val and not HHMM.fullmatch(val):
                    raise ValidationError(_("La hora debe tener formato HH:MM."))

    @api.model
    def _task_domain_for_order(self, order):
        """Relaciones nativas Odoo 18 sale_project, nunca coincidencia textual."""
        task_fields = self.env["project.task"]._fields
        project_fields = self.env["project.project"]._fields
        clauses = []
        if "sale_order_id" in task_fields:
            clauses.append([("sale_order_id", "=", order.id)])
        if "sale_line_id" in task_fields:
            clauses.append([("sale_line_id.order_id", "=", order.id)])
        if "sale_order_id" in project_fields:
            clauses.append([("project_id.sale_order_id", "=", order.id)])
        if "sale_line_id" in project_fields:
            clauses.append([("project_id.sale_line_id.order_id", "=", order.id)])
        return expression.OR(clauses) if clauses else [("id", "=", 0)]

    @api.model
    def _tasks_for_order(self, order, limit=50):
        return self.env["project.task"].sudo().search(
            self._task_domain_for_order(order), order="name, id", limit=limit
        )

    @api.constrains("order_id", "task_id")
    def _check_task_belongs_to_order(self):
        for report in self:
            if report.order_id and report.task_id:
                relation = self._task_domain_for_order(report.order_id)
                if not self.env["project.task"].sudo().search_count(
                    expression.AND([[("id", "=", report.task_id.id)], relation])
                ):
                    raise ValidationError(_("La tarea no está relacionada con el PV indicado."))

    @api.constrains("work1_start", "work1_end", "work2_enabled", "work2_start", "work2_end")
    def _check_valid_work_hours(self):
        for report in self:
            intervals = [(report.work1_start, report.work1_end)]
            if report.work2_enabled:
                intervals.append((report.work2_start, report.work2_end))
            for first, last in intervals:
                if first and last:
                    valid_work_hours(first, last)
            if len(intervals) == 2 and all(all(pair) for pair in intervals):
                valid_work_hours(report.work1_start, report.work1_end, report.work2_enabled,
                                 report.work2_start, report.work2_end)

    @api.constrains("travel1_enabled", "travel1_depart", "travel1_arrive",
                    "travel2_enabled", "travel2_depart", "travel2_arrive")
    def _check_valid_travel_hours(self):
        for report in self:
            for enabled, depart, arrive in (
                (report.travel1_enabled, report.travel1_depart, report.travel1_arrive),
                (report.travel2_enabled, report.travel2_depart, report.travel2_arrive),
            ):
                # El autoguardado permite tramos todavía incompletos.
                if enabled and depart and arrive:
                    valid_travel_interval(depart, arrive)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if "vehicle_id" in vals:
                order = self.env["sale.order"].browse(vals.get("order_id") or self.env.context.get("default_order_id"))
                vals.update(self._fleet_vehicle_values(vals["vehicle_id"], order.company_id))
            if "deadline_at" not in vals:
                vals["deadline_at"] = close_deadline_utc(
                    vals.get("work_date") or current_work_date(), configured_close_time(self.env)
                )
            if "participant_ids" not in vals and vals.get("employee_id"):
                vals["participant_ids"] = [(6, 0, [vals["employee_id"]])]
            if vals.get("name", "Nuevo") == "Nuevo":
                vals["name"] = self.env["ir.sequence"].next_by_code("employee.work.report") or "Nuevo"
        return super().create(vals_list)

    def action_delete_from_task(self):
        """Eliminar un duplicado desde el formulario de la tarea, con confirmación.

        Se eliminan únicamente las horas/adjuntos generados POR este parte,
        no las imputaciones manuales ni otros ficheros de la tarea.
        """
        if not (self.env.user.has_group("hr_attendance.group_hr_attendance_manager")
                or self.env.user.has_group("project.group_project_manager")):
            raise UserError(_("Solo un responsable de Proyecto o Asistencias puede eliminar un parte."))
        self.unlink()
        return {"type": "ir.actions.act_window_close"}

    def unlink(self):
        """Quitar referencias generadas antes de borrar, sin dejar huérfanos.

        account.analytic.line.work_report_id es restrict, por lo que debemos
        eliminar antes las líneas creadas por este parte. Los adjuntos pueden
        compartir store_fname; nunca se elimina manualmente un objeto S3.
        """
        media = self.mapped("media_ids")
        pdfs = self.mapped("pdf_attachment_id").exists()
        attachments = (pdfs | media.mapped("attachment_id")).exists()
        # No borrar adjuntos referenciados por otro parte, ni los documentos
        # de la tarea ajenos a esta funcionalidad.
        attachments_to_delete = self.env["ir.attachment"]
        for att in attachments:
            other_pdf = self.search_count([
                ("id", "not in", self.ids), ("pdf_attachment_id", "=", att.id),
            ])
            other_media = self.env["employee.work.report.media"].search_count([
                ("report_id", "not in", self.ids), ("attachment_id", "=", att.id),
            ])
            if not (other_pdf or other_media):
                attachments_to_delete |= att
        self.mapped("timesheet_ids").sudo().unlink()
        media.unlink()   # temporales tras commit (no durante la transacción)
        result = super().unlink()
        attachments_to_delete.sudo().unlink()
        return result

    def write(self, vals):
        if "vehicle_id" in vals:
            if len(self) != 1:
                for report in self.sorted("id"):
                    report.write(vals)
                return True
            company = (self.env["sale.order"].browse(vals["order_id"]).company_id
                       if "order_id" in vals else self.order_id.company_id)
            vals = {**vals, **self._fleet_vehicle_values(vals["vehicle_id"], company)}
        content_changed = bool(set(vals).intersection(REPORT_CONTENT_FIELDS))
        if content_changed and "has_user_changes" not in vals:
            vals = dict(vals, has_user_changes=True)
        if "work_date" in vals and "deadline_at" not in vals:
            vals = dict(vals, deadline_at=close_deadline_utc(
                vals["work_date"], configured_close_time(self.env)
            ))
        if content_changed and "revision" not in vals:
            for report in self.sorted('id'):
                report._lock_for_edit()
                super(EmployeeWorkReport, report).write(dict(vals, revision=report.revision + 1))
            return True
        return super().write(vals)


class EmployeeWorkReportLine(models.Model):
    _name = "employee.work.report.line"
    _description = "Partida de trabajo realizado"
    _order = "sequence, id"

    report_id = fields.Many2one(
        "employee.work.report", required=True, ondelete="cascade", index=True,
    )
    sequence = fields.Integer(default=10)
    partida = fields.Char(string="Partida", size=80)
    description = fields.Text(string="Descripción de trabajos realizados")


class EmployeeWorkReportMaterial(models.Model):
    _name = "employee.work.report.material"
    _description = "Material instalado en parte de trabajo"
    _order = "sequence, id"

    report_id = fields.Many2one("employee.work.report", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(default=10)
    code = fields.Char(string="SKU", size=80)
    partida = fields.Char(string="Partida", size=80)
    origin = fields.Selection([("op", "ÓPTIMA"), ("al", "Almacén"), ("fg", "Furgoneta")], string="Origen")
    description = fields.Char(string="Descripción", size=300)
    quantity = fields.Float(string="Cantidad", digits=(12, 3), required=True, default=1)
    unit = fields.Selection([("ud", "Unidades"), ("m", "Metros")], default="ud", required=True)

    # No aplicar NOT NULL SQL sobre registros de fases anteriores que podrían
    # carecer de SKU: se obliga para todas las altas y cambios de SKU nuevos.
    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not isinstance(vals.get("code"), str) or not vals["code"].strip():
                raise ValidationError(_("El SKU del material es obligatorio."))
            vals["code"] = vals["code"].strip()
        return super().create(vals_list)

    def write(self, vals):
        if "code" in vals:
            if not isinstance(vals["code"], str) or not vals["code"].strip():
                raise ValidationError(_("El SKU del material es obligatorio."))
            vals = dict(vals, code=vals["code"].strip())
        return super().write(vals)

    @api.constrains("quantity")
    def _check_quantity(self):
        for line in self:
            if line.quantity <= 0:
                raise ValidationError(_("La cantidad del material debe ser superior a cero."))


class EmployeeWorkReportDelivery(models.Model):
    _name = "employee.work.report.delivery"
    _description = "Albarán asociado a parte de trabajo"
    _order = "sequence, id"

    report_id = fields.Many2one("employee.work.report", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(default=10)
    warehouse = fields.Char(string="Almacén", size=120)
    number = fields.Char(string="Número de albarán", required=True, size=120)
    withdrawn_by = fields.Char(string="Material retirado por", size=160)
    reference = fields.Char(string="Referencia", size=160)


class EmployeeWorkReportSignature(models.Model):
    _name = "employee.work.report.signature"
    _description = "Firma del operario en parte diario"

    report_id = fields.Many2one("employee.work.report", required=True, ondelete="cascade", index=True)
    employee_id = fields.Many2one("hr.employee", required=True, ondelete="restrict", index=True)
    signature = fields.Binary(string="Firma del operario", attachment=True, copy=False)
    signed_at = fields.Datetime(string="Fecha y hora de la firma", copy=False)

    @api.constrains("report_id", "employee_id")
    def _check_signer_is_participant(self):
        for row in self:
            if row.employee_id not in row.report_id.participant_ids:
                raise ValidationError(_("Solo los operarios participantes pueden firmar su parte."))

    _sql_constraints = [
        ("report_employee_unique", "unique(report_id, employee_id)",
         "Cada operario solo puede tener una firma por parte."),
    ]


class AccountAnalyticLine(models.Model):
    _inherit = "account.analytic.line"

    work_report_id = fields.Many2one(
        "employee.work.report", string="Parte de trabajo ÓPTIMA",
        ondelete="restrict", index=True, copy=False, readonly=True,
    )
    work_report_pdf_id = fields.Many2one(
        "ir.attachment", string="PDF del parte de trabajo",
        related="work_report_id.pdf_attachment_id", readonly=True,
    )

    _sql_constraints = [
        ("work_report_employee_unique", "unique(work_report_id, employee_id)",
         "Ya existe un parte de horas de este operario para este parte de trabajo."),
    ]


class ProjectTask(models.Model):
    _inherit = "project.task"

    employee_work_report_ids = fields.One2many(
        "employee.work.report", "task_id", string="Partes de trabajo ÓPTIMA", readonly=True,
    )
