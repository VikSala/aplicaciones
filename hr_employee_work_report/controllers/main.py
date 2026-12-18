"""RPC móvil de partes asignados; sesión PIN y participación verificadas."""

import re
import base64
import binascii
import hashlib
import json
import os
import secrets
from pathlib import Path
from psycopg2 import OperationalError
from werkzeug.wsgi import wrap_file
from odoo.http import Response
from odoo import fields
from odoo.exceptions import UserError, ValidationError

from odoo import http
from odoo.http import request

from odoo.addons.hr_attendance_employee_portal.controllers.main import authorized_employee, SESSION_KEY
from odoo.addons.hr_employee_work_report.models.work_report import current_work_date
from odoo.addons.hr_employee_work_report.models.media import (
    EXT_MIME, MAX_FILES, MAX_TOTAL, MAX_FILE_SIZE, _valid_magic, staging_path,
)


def _reply_error(message, code="error"):
    return {"ok": False, "code": code, "message": message}


TIME_FIELDS = (
    "travel1_depart", "travel1_arrive", "travel2_depart", "travel2_arrive",
    "work1_start", "work1_end", "work2_start", "work2_end",
)
TEXT_FIELDS = {
    "travel1_from": 180, "travel1_to": 180,
    "travel2_from": 180, "travel2_to": 180,
    "observations": 6000, "draft_partida": 80, "draft_description": 5000,
}
BOOL_FIELDS = ("travel1_enabled", "travel2_enabled", "work2_enabled")
TIME_PATTERN = re.compile(r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")


def _line_data(line):
    return {"id": line.id, "partida": line.partida or "",
            "description": line.description or ""}


def _image(binary):
    if not binary:
        return ""
    data = binary.decode("ascii") if isinstance(binary, bytes) else binary
    return "data:image/png;base64," + data


def _material_data(line):
    return {"id": line.id, "code": line.code or "", "partida": line.partida or "",
            "origin": line.origin or "", "description": line.description or "",
            "quantity": line.quantity, "unit": line.unit or "ud"}


def _delivery_data(line):
    return {"id": line.id, "warehouse": line.warehouse or "", "number": line.number or "",
            "withdrawn_by": line.withdrawn_by or "", "reference": line.reference or ""}


def _report_data(report, include_images=True):
    return {
        "id": report.id,
        "revision": report.revision, "reset_version": report.reset_version,
        "questionnaire_completed": report.questionnaire_completed,
        "visit_complete": report._daily_complete(),
        "published": bool(report.channel_sent_at),
        "prepared": bool(report.channel_prepared_at),
        "editor_missing": report.report_type == "collective" and not report.channel_prepared_at and (not report.last_editor_id or report.last_editor_id not in report.participant_ids),
        "name": report.name,
        "pv": report.order_id.name,
        "order_id": report.order_id.id,
        "task_id": report.task_id.id,
        "task_name": report.task_id.name,
        "customer": report.customer_id.name or "",
        "report_type": report.report_type,
        "owner_id": report.employee_id.id,
        "participants": [{"id": emp.id, "name": emp.name} for emp in report.participant_ids.sorted("name")],
        "customer_signer": report.customer_signer or "",
        "customer_signature": _image(report.customer_signature) if include_images else "",
        "customer_signed": bool(report.customer_signature),
        "operator_signatures": [
            {"employee_id": row.employee_id.id, "name": row.employee_id.name,
             "signed_at": fields.Datetime.to_string(row.signed_at) if row.signed_at else "",
             "image": _image(row.signature) if include_images else ""}
            for row in report.signature_ids.filtered("signature")
        ],
        "materials": [_material_data(row) for row in report.material_ids.sorted("sequence")],
        "deliveries": [_delivery_data(row) for row in report.delivery_ids.sorted("sequence")],
        "work_date": str(report.work_date),
        "state": report.state,
        "editable": report._portal_editable(),
        "media": [{"id": m.id, "name": m.name, "size": m.size_bytes,
                   "mimetype": m.mimetype, "state": m.state}
                  for m in report.media_ids.sorted("id")],
        "vehicle_name": report.vehicle_name or "",
        **({"vehicle_options": report._portal_vehicle_options()} if include_images else {}),
        "form": {
            "vehicle_id": report._portal_vehicle_value(),
            **{f: report[f] or "" for f in (*TEXT_FIELDS.keys(), *TIME_FIELDS)},
            **{f: bool(report[f]) for f in BOOL_FIELDS},
            "work_finished": report.work_finished or "",
        },
        "work_lines": [_line_data(line) for line in report.work_line_ids.sorted("sequence")],
    }


class EmployeeWorkReportPortal(http.Controller):
    @staticmethod
    def _employee_or_error():
        employee = authorized_employee("work_report")
        if not employee:
            return None, _reply_error("Sesion caducada. Introduce de nuevo tu PIN.", "unauthorized")
        if not request.env["hr.employee.portal.action"].sudo().employee_has_action(employee, "work_report"):
            return None, _reply_error("Tu departamento no tiene acceso a los partes de trabajo.", "forbidden")
        return employee, None

    @staticmethod
    def _editable_report(employee, report_id, lock=False, reset_version=None):
        try:
            rid = int(report_id)
        except (ValueError, TypeError):
            return None, _reply_error("Parte de trabajo no valido.")
        report = request.env["employee.work.report"].sudo().search([
            ("id", "=", rid),
            ("participant_ids", "in", [employee.id]),
        ], limit=1)
        if not report:
            return None, _reply_error("No tienes acceso a este parte.", "forbidden")
        if lock:
            if not report._lock_for_edit() or employee not in report.participant_ids:
                return None, _reply_error("El parte ya no está asignado a tu usuario.", "forbidden")
            if type(reset_version) is not int or reset_version != report.reset_version:
                return None, _reply_error("El parte se ha restablecido. Actualiza antes de continuar.", "conflict")
        # Bloqueo efectivo por fecha en el servidor, no depende de ejecutar ir.cron.
        if not report._portal_editable():
            return None, _reply_error("Este parte ya no es editable.", "expired")
        return report, None

    @http.route("/hr_employee_portal/work_report/orders", type="json", auth="public")
    def search_orders(self, **kwargs):
        return _reply_error("La asignación y creación de partes corresponde a Administración.", "forbidden")

    @http.route("/hr_employee_portal/work_report/list", type="json", auth="public")
    def list_reports(self):
        employee, err = self._employee_or_error()
        if err:
            return err
        return self._today_list(employee)

    @staticmethod
    def _today_list(employee):
        today = current_work_date()
        reports = request.env["employee.work.report"].sudo().search([
            ("participant_ids", "in", [employee.id]), ("work_date", "=", today),
            ("state", "=", "draft"),
        ], order="id").filtered(lambda row: row._portal_editable())
        daily = request.env["employee.work.report.daily"].sudo()._find(employee, today)
        rows = [_report_data(report, include_images=False) for report in reports]
        return {"ok": True, "reports": rows,
                "daily": daily._portal_data() if rows and all(r["visit_complete"] for r in rows) else False}

    @http.route("/hr_employee_portal/work_report/daily/pauses", type="json", auth="public")
    def daily_pauses(self, daily_id=None, version=None, pauses=None):
        employee, err = self._employee_or_error()
        if err:
            return err
        daily = request.env["employee.work.report.daily"].sudo()._find(employee, current_work_date())
        if not daily or daily.id != daily_id or not daily.ready or daily.version != version:
            return _reply_error("El parte diario ha cambiado. Vuelve a abrir la lista.", "conflict")
        if daily.delivery_state != "draft" or not self._today_list(employee)["daily"]:
            return _reply_error("El parte diario ya no es editable.", "expired")
        try:
            daily._save_breaks(pauses)
        except ValidationError as exc:
            return _reply_error(str(exc))
        return {"ok": True, "daily": daily._portal_data()}

    @http.route("/hr_employee_portal/work_report/daily/finish", type="json", auth="public")
    def daily_finish(self, daily_id=None, version=None, pauses=None):
        employee, err = self._employee_or_error()
        if err:
            return err
        daily = request.env["employee.work.report.daily"].sudo()._find(employee, current_work_date())
        if not daily or type(daily_id) is not int or daily.id != daily_id:
            return _reply_error("Este parte diario no te corresponde.", "forbidden")
        try:
            with request.env.cr.savepoint():
                daily._finish_for_portal(employee, version, pauses)
        except OperationalError:
            raise  # Mantener el reintento transaccional de Odoo.
        except UserError as exc:
            return _reply_error(str(exc))
        except Exception:
            import logging
            logging.getLogger(__name__).exception("Error al preparar los PDF del diario %s", daily.id)
            return _reply_error("No se pudieron preparar los PDF. Revisa las pausas e intenta finalizar de nuevo.")
        return {"ok": True, "daily": daily._portal_data()}

    @http.route("/hr_employee_portal/work_report/daily/<int:daily_id>/pdf", type="http",
                auth="public", methods=["GET"])
    def daily_pdf(self, daily_id):
        employee, err = self._employee_or_error()
        if err:
            return request.not_found()
        daily = request.env["employee.work.report.daily"].sudo()._find(employee, current_work_date())
        if not daily or daily.id != daily_id or not daily.ready or not self._today_list(employee)["daily"]:
            return request.not_found()
        return request.make_response(daily._pdf_bytes(), headers=[
            ("Content-Type", "application/pdf"), ("Cache-Control", "no-store, private"),
            ("Content-Disposition", "inline; filename=parte-diario-%s.pdf" % daily.work_date),
            ("X-Content-Type-Options", "nosniff"),
        ])

    @http.route("/hr_employee_portal/work_report/create", type="json", auth="public")
    def create_report(self, **kwargs):
        return _reply_error("La asignación y creación de partes corresponde a Administración.", "forbidden")

    @http.route("/hr_employee_portal/work_report/get", type="json", auth="public")
    def get_report(self, report_id=None):
        employee, err = self._employee_or_error()
        if err:
            return err
        report, err = self._editable_report(employee, report_id)
        if err:
            return err
        return {"ok": True, "report": _report_data(report)}

    @http.route("/hr_employee_portal/work_report/sync", type="json", auth="public")
    def sync_report(self, report_id=None, revision=None):
        # Una consulta pasiva no prolonga una sesión PIN abandonada.
        previous = dict(request.session.get(SESSION_KEY) or {})
        employee, err = self._employee_or_error()
        if err:
            return err
        if previous:
            request.session[SESSION_KEY] = previous
        if not report_id:
            return self._today_list(employee)
        report, err = self._editable_report(employee, report_id)
        if err:
            return err
        if revision == report.revision:
            return {"ok": True, "unchanged": True}
        return {"ok": True, "report": _report_data(report)}

    @http.route("/hr_employee_portal/work_report/questionnaire/complete", type="json", auth="public")
    def complete_questionnaire(self, report_id=None, reset_version=None):
        employee, err = self._employee_or_error()
        if err:
            return err
        report, err = self._editable_report(employee, report_id, lock=True, reset_version=reset_version)
        if err:
            return err
        try:
            report._complete_questionnaire()
        except ValidationError as exc:
            return _reply_error(str(exc))
        return {"ok": True, "report": _report_data(report)}

    @http.route("/hr_employee_portal/work_report/reset", type="json", auth="public")
    def reset_report(self, report_id=None, reset_version=None, revision=None):
        employee, err = self._employee_or_error()
        if err: return err
        report, err = self._editable_report(employee, report_id, lock=True, reset_version=reset_version)
        if err: return err
        if type(revision) is not int or revision != report.revision:
            return _reply_error("El parte ha cambiado desde la confirmación. Actualiza y vuelve a confirmar.", "conflict")
        report._reset_content(employee)
        return {"ok": True, "report": _report_data(report)}

    @http.route("/hr_employee_portal/work_report/update", type="json", auth="public")
    def update_report(self, **kwargs):
        return _reply_error("La asignación y creación de partes corresponde a Administración.", "forbidden")

    @http.route("/hr_employee_portal/work_report/delete", type="json", auth="public")
    def delete_report(self, **kwargs):
        return _reply_error("La asignación y creación de partes corresponde a Administración.", "forbidden")

    @http.route("/hr_employee_portal/work_report/details/update", type="json", auth="public")
    def update_details(self, report_id=None, details=None, reset_version=None, expected=None):
        employee, err = self._employee_or_error()
        if err:
            return err
        report, err = self._editable_report(employee, report_id, lock=True, reset_version=reset_version)
        if err:
            return err
        if not isinstance(details, dict):
            return _reply_error("Los datos enviados no son válidos.")
        allowed = set(TEXT_FIELDS) | set(TIME_FIELDS) | set(BOOL_FIELDS) | {"work_finished", "vehicle_id"}
        if not set(details).issubset(allowed):
            return _reply_error("Hay campos no permitidos en este formulario.")
        vals = {}
        if "vehicle_id" in details:
            value = details["vehicle_id"]
            if not isinstance(value, str) or (value and not re.fullmatch(r"[1-9][0-9]{0,9}", value)):
                return _reply_error("Selecciona un vehículo registrado de la lista o indica que no se ha utilizado.")
            vehicle_id = int(value) if value else False
            if vehicle_id and vehicle_id > 2147483647:
                return _reply_error("El vehículo seleccionado no es válido.")
            vals["vehicle_id"] = vehicle_id
        for name, max_size in TEXT_FIELDS.items():
            if name in details:
                value = details[name]
                if not isinstance(value, str) or len(value) > max_size:
                    return _reply_error("El texto es demasiado largo o no es válido.")
                vals[name] = value.strip() or False
        for name in TIME_FIELDS:
            if name in details:
                value = details[name]
                if not isinstance(value, str) or (value and not TIME_PATTERN.fullmatch(value)):
                    return _reply_error("Introduce las horas en formato HH:MM.")
                vals[name] = value or False
        for name in BOOL_FIELDS:
            if name in details:
                if not isinstance(details[name], bool):
                    return _reply_error("La respuesta Sí/No no es válida.")
                vals[name] = details[name]
        if "work_finished" in details:
            if details["work_finished"] not in ("", "yes", "no"):
                return _reply_error("Indica si el trabajo está finalizado.")
            vals["work_finished"] = details["work_finished"] or False
        # Evitar que los datos ocultos sobrevivan a una respuesta condicional «No».
        enabled = lambda key: vals.get(key, report[key])
        for flag, dependent in (
            ("travel1_enabled", ("travel1_depart", "travel1_arrive", "travel1_from", "travel1_to")),
            ("travel2_enabled", ("travel2_depart", "travel2_arrive", "travel2_from", "travel2_to")),
            ("work2_enabled", ("work2_start", "work2_end")),
        ):
            if flag in vals and not enabled(flag):
                vals.update({key: False for key in dependent})
            elif not enabled(flag) and any(vals.get(key) for key in dependent):
                return _reply_error("Otro operario ha desactivado este tramo. Actualiza el parte.", "conflict")
        if "travel1_enabled" in vals and not enabled("travel1_enabled"):
            vals["travel2_enabled"] = False
            vals.update({key: False for key in ("travel2_depart", "travel2_arrive", "travel2_from", "travel2_to")})
        if vals:
            current = _report_data(report, include_images=False)["form"]
            if not isinstance(expected, dict) or any(
                key not in expected or (current[key] != expected[key] and current[key] != (
                    str(value) if key == "vehicle_id" and value else (value or (False if key in BOOL_FIELDS else ""))))
                for key, value in vals.items()
            ):
                return _reply_error("Otro operario ha cambiado estos campos. Actualiza el parte antes de sobrescribirlos.", "conflict")
            try:
                with request.env.cr.savepoint():
                    # Un reintento sin cambios no debe apropiarse de la autoría.
                    if any((report.vehicle_id.id if k == "vehicle_id" else report[k]) != v
                           for k, v in vals.items()):
                        report.write(dict(vals, last_editor_id=employee.id))
            except ValidationError as exc:
                return _reply_error(str(exc))
        return {"ok": True, "report": _report_data(report)}

    @http.route("/hr_employee_portal/work_report/line/add", type="json", auth="public")
    def add_line(self, report_id=None, partida="", description="", reset_version=None, expected=None):
        employee, err = self._employee_or_error()
        if err:
            return err
        report, err = self._editable_report(employee, report_id, lock=True, reset_version=reset_version)
        if err:
            return err
        if not isinstance(partida, str) or len(partida) > 80:
            return _reply_error("La partida no es válida (máximo 80 caracteres).")
        if not isinstance(description, str) or not description.strip() or len(description) > 5000:
            return _reply_error("Escribe una descripción del trabajo (máximo 5000 caracteres).")
        if len(report.work_line_ids) >= 100:
            return _reply_error("Has alcanzado el límite de 100 partidas por parte.")
        max_seq = max(report.work_line_ids.mapped("sequence"), default=0)
        line = request.env["employee.work.report.line"].sudo().create({
            "report_id": report.id, "partida": partida.strip(),
            "description": description.strip(), "sequence": max_seq + 10,
        })
        report._touch_content(employee)
        return {"ok": True, "line": _line_data(line)}

    @http.route("/hr_employee_portal/work_report/line/update", type="json", auth="public")
    def update_line(self, report_id=None, line_id=None, partida="", description="", reset_version=None, expected=None):
        employee, err = self._employee_or_error()
        if err:
            return err
        report, err = self._editable_report(employee, report_id, lock=True, reset_version=reset_version)
        if err:
            return err
        try:
            line_id = int(line_id)
        except (ValueError, TypeError):
            return _reply_error("La partida seleccionada no es válida.")
        line = report.work_line_ids.filtered(lambda l: l.id == line_id)[:1]
        if not line:
            return _reply_error("La partida ya no existe en este parte. Actualiza antes de continuar.", "conflict")
        if not isinstance(partida, str) or len(partida) > 80:
            return _reply_error("La partida es demasiado larga.")
        if not isinstance(description, str) or len(description) > 5000:
            return _reply_error("La descripción es demasiado larga.")
        proposed = {"partida": partida.strip(), "description": description.strip()}
        if not isinstance(expected, dict) or not all(k in expected for k in proposed):
            return _reply_error("Actualiza la partida antes de editarla.", "conflict")
        vals = {k: v for k, v in proposed.items() if v != expected[k]}
        if any((line[k] or "") not in (expected[k], v) for k, v in vals.items()):
            return _reply_error("Otro operario ha editado esta partida. Actualiza antes de continuar.", "conflict")
        if any((line[k] or "") != v for k, v in vals.items()):
            line.write(vals)
            report._touch_content(employee)
        return {"ok": True, "line": _line_data(line)}

    @http.route("/hr_employee_portal/work_report/line/delete", type="json", auth="public")
    def delete_line(self, report_id=None, line_id=None, reset_version=None, expected=None):
        employee, err = self._employee_or_error()
        if err:
            return err
        report, err = self._editable_report(employee, report_id, lock=True, reset_version=reset_version)
        if err:
            return err
        try:
            line_id = int(line_id)
        except (ValueError, TypeError):
            return _reply_error("La partida seleccionada no es válida.")
        line = report.work_line_ids.filtered(lambda l: l.id == line_id)[:1]
        if not line:
            return _reply_error("La partida ya no existe en este parte. Actualiza antes de continuar.", "conflict")
        if expected != _line_data(line):
            return _reply_error("La partida ha cambiado. Actualiza antes de eliminarla.", "conflict")
        line.unlink()
        report._touch_content(employee)
        return {"ok": True}


    @http.route("/hr_employee_portal/work_report/employees", type="json", auth="public")
    def employees(self, **kwargs):
        return _reply_error("La asignación y creación de partes corresponde a Administración.", "forbidden")

    @http.route("/hr_employee_portal/work_report/participants", type="json", auth="public")
    def participants(self, **kwargs):
        return _reply_error("La asignación y creación de partes corresponde a Administración.", "forbidden")

    def _row(self, kind, action, report_id=None, row_id=None, data=None, reset_version=None, expected=None):
        employee, err = self._employee_or_error()
        if err: return err
        report, err = self._editable_report(employee, report_id, lock=True, reset_version=reset_version)
        if err: return err
        if kind not in ("material", "delivery") or action not in ("add", "update", "delete"):
            return _reply_error("Operación no válida.")
        rows = report.material_ids if kind == "material" else report.delivery_ids
        model = "employee.work.report.material" if kind == "material" else "employee.work.report.delivery"
        formatter = _material_data if kind == "material" else _delivery_data
        if action != "add":
            if type(row_id) is not int or row_id <= 0:
                return _reply_error("Línea no válida.")
            entry = rows.filtered(lambda item: item.id == row_id)[:1]
            if not entry: return _reply_error("La línea ya no existe en este parte. Actualiza antes de continuar.", "conflict")
        if action == "delete":
            if expected != formatter(entry):
                return _reply_error("La línea ha cambiado. Actualiza antes de eliminarla.", "conflict")
            entry.unlink()
            report._touch_content(employee)
            return {"ok": True}
        vals, error = _validated_row(data, MATERIAL_TEXT if kind == "material" else DELIVERY_TEXT, kind)
        if error: return _reply_error(error)
        if action == "add":
            if len(rows) >= 150: return _reply_error("Se ha alcanzado el límite de líneas.")
            if kind == "material":
                if not vals.get("code") or not vals.get("quantity", 1) > 0:
                    return _reply_error("Indica el SKU y una cantidad positiva del material.")
            elif not vals.get("number"):
                return _reply_error("El número de albarán es obligatorio.")
            vals.update({"report_id": report.id, "sequence": max(rows.mapped("sequence"), default=0) + 10})
            entry = request.env[model].sudo().create(vals)
        else:
            if kind == "material" and "code" in vals and not vals["code"]:
                return _reply_error("El SKU del material es obligatorio.")
            if kind == "delivery" and "number" in vals and not vals["number"]:
                return _reply_error("El número de albarán es obligatorio.")
            current = formatter(entry)
            if not isinstance(expected, dict) or not set(data).issubset(expected):
                return _reply_error("Actualiza la línea antes de editarla.", "conflict")
            vals = {k: v for k, v in vals.items() if data[k] != expected[k]}
            if any(current[k] not in (expected[k], v if v is not False else "") for k, v in vals.items()):
                return _reply_error("Otro operario ha editado esta línea. Actualiza antes de continuar.", "conflict")
            if not any((entry[k] or False) != v for k, v in vals.items()):
                return {"ok": True, "line": current}
            entry.write(vals)
        report._touch_content(employee)
        return {"ok": True, "line": formatter(entry)}

    @http.route("/hr_employee_portal/work_report/signature", type="json", auth="public")
    def signature(self, report_id=None, kind=None, image=None, signer=None, clear=False, reset_version=None, expected=None):
        employee, err = self._employee_or_error()
        if err: return err
        report, err = self._editable_report(employee, report_id, lock=True, reset_version=reset_version)
        if err: return err
        if type(clear) is not bool or kind not in ("customer", "operator"):
            return _reply_error("Firma no válida.")
        if not clear and not _valid_signature(image):
            return _reply_error("La firma debe ser una imagen PNG válida.")
        if kind == "customer":
            if expected != _image(report.customer_signature):
                return _reply_error("La firma del cliente ha cambiado. Actualiza antes de continuar.", "conflict")
            if not isinstance(signer, str) or len(signer) > 160:
                return _reply_error("Indica el nombre de quien firma por el cliente.")
            if (report.customer_signer or "") == signer.strip() and expected == ("" if clear else _image(image)):
                return {"ok": True, "report": _report_data(report)}
            report.write({"customer_signer": signer.strip() or False,
                          "customer_signature": False if clear else image})
        else:
            row = report.signature_ids.filtered(lambda item: item.employee_id == employee)[:1]
            if expected != (_image(row.signature) if row else ""):
                return _reply_error("Tu firma ha cambiado en otro dispositivo. Actualiza antes de continuar.", "conflict")
            if expected == ("" if clear else _image(image)):
                return {"ok": True, "report": _report_data(report)}
            vals = {"signature": False if clear else image,
                    "signed_at": False if clear else fields.Datetime.now()}
            if row:
                row.write(vals)
            elif not clear:
                vals.update({"report_id": report.id, "employee_id": employee.id})
                request.env["employee.work.report.signature"].sudo().create(vals)
        report._touch_content(employee)
        return {"ok": True, "report": _report_data(report)}

    @http.route("/hr_employee_portal/work_report/material/add", type="json", auth="public")
    def material_add(self, **kwargs):
        return self._row("material", "add", **kwargs)

    @http.route("/hr_employee_portal/work_report/material/update", type="json", auth="public")
    def material_update(self, **kwargs):
        return self._row("material", "update", **kwargs)

    @http.route("/hr_employee_portal/work_report/material/delete", type="json", auth="public")
    def material_delete(self, **kwargs):
        return self._row("material", "delete", **kwargs)

    @http.route("/hr_employee_portal/work_report/delivery/add", type="json", auth="public")
    def delivery_add(self, **kwargs):
        return self._row("delivery", "add", **kwargs)

    @http.route("/hr_employee_portal/work_report/delivery/update", type="json", auth="public")
    def delivery_update(self, **kwargs):
        return self._row("delivery", "update", **kwargs)

    @http.route("/hr_employee_portal/work_report/delivery/delete", type="json", auth="public")
    def delivery_delete(self, **kwargs):
        return self._row("delivery", "delete", **kwargs)

    @http.route(
        "/hr_employee_portal/work_report/pdf/<int:report_id>",
        type="http", auth="public", methods=["GET"], csrf=False,
    )
    def preview_pdf(self, report_id, **kwargs):
        """El PDF solo es visible para un participante con sesión PIN válida."""
        employee = authorized_employee("work_report")
        if not employee or not request.env["hr.employee.portal.action"].sudo().employee_has_action(employee, "work_report"):
            return request.not_found()
        report = request.env["employee.work.report"].sudo().search([
            ("id", "=", report_id), ("participant_ids", "in", [employee.id]),
        ], limit=1)
        if not report or not report._portal_editable():
            return request.not_found()
        # La previsualización no archiva, no cierra y no genera horas.
        try:
            content = report._pdf_bytes()
        except Exception:
            import logging
            logging.getLogger(__name__).exception("No se pudo previsualizar PDF parte %s", report_id)
            response = request.make_response(
                "No se pudo generar la previsualización PDF. Contacta con administración.",
                headers=[("Content-Type", "text/plain; charset=utf-8"), ("Cache-Control", "no-store")],
            )
            response.status_code = 500
            return response
        return request.make_response(content, headers=[
            ("Content-Type", "application/pdf"),
            ("Content-Disposition", "inline; filename=parte-%s.pdf" % report_id),
            ("Cache-Control", "no-store, private"),
            ("X-Content-Type-Options", "nosniff"),
        ])


    @http.route("/hr_employee_portal/work_report/media/token", type="json", auth="public")
    def media_upload_token(self, report_id=None):
        employee, err = self._employee_or_error()
        if err: return err
        report, err = self._editable_report(employee, report_id)
        if err: return err
        return {"ok": True, "csrf_token": request.csrf_token(), "reset_version": report.reset_version}

    @staticmethod
    def _media_http_response(result, status=200):
        response = request.make_response(json.dumps(result, ensure_ascii=False), headers=[
            ("Content-Type", "application/json; charset=utf-8"),
            ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
        ])
        response.status_code = status
        return response

    @http.route("/hr_employee_portal/work_report/media/upload", type="http", auth="public",
                methods=["POST"], csrf=True)
    def media_upload(self, **kwargs):
        """Multipart a disco privado; un fichero por solicitud, sin ir.attachment."""
        employee, err = self._employee_or_error()
        if err: return self._media_http_response(err, 403)
        report, err = self._editable_report(employee, kwargs.get("report_id"))
        if err: return self._media_http_response(err, 403)
        upload = request.httprequest.files.get("file")
        if not upload or not upload.filename:
            return self._media_http_response(_reply_error("Selecciona un archivo multimedia."), 400)
        name = os.path.basename(upload.filename.replace("\\", "/")).strip()
        name = "".join(c for c in name if ord(c) >= 32 and c not in "\x7f\r\n")[:180]
        if not name or len(name.encode("utf-8")) > 240:
            return self._media_http_response(_reply_error("Nombre de archivo no válido."), 400)
        ext = Path(name).suffix.lower()
        mime = EXT_MIME.get(ext)
        if not mime:
            return self._media_http_response(_reply_error("Solo se admiten imágenes, vídeos y audios."), 400)
        media_model = request.env["employee.work.report.media"].sudo()
        # Comprobación inicial sin bloquear el parte durante la transferencia:
        # el bloqueo se toma al FINAL, antes de registrar metadatos.
        rows = report.media_ids
        if len(rows) >= MAX_FILES or sum(rows.mapped("size_bytes")) >= MAX_TOTAL:
            return self._media_http_response(_reply_error("Has alcanzado el límite de adjuntos del parte."), 400)
        key = secrets.token_hex(16)
        source = staging_path(request.env.cr.dbname, key)
        size = 0
        sha1 = hashlib.sha1()
        sha256 = hashlib.sha256()
        try:
            with os.fdopen(os.open(source, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as handle:
                head = b""
                while True:
                    block = upload.stream.read(1024 * 1024)
                    if not block: break
                    if len(head) < 32: head = (head + block)[:32]
                    size += len(block)
                    if size > MAX_FILE_SIZE or size + sum(rows.mapped("size_bytes")) > MAX_TOTAL:
                        raise ValueError("El archivo supera el límite (200 MB por archivo; 1 GB por parte).")
                    sha1.update(block)
                    sha256.update(block)
                    handle.write(block)
                handle.flush()
            if not size or not _valid_magic(ext, head):
                raise ValueError("El contenido no coincide con un archivo multimedia compatible.")
            # Bloquear solo mientras se comprueba la cuota definitiva y se
            # crea la fila: dos operarios pueden subir archivos en paralelo
            # sin dejar la tarea de cierre nocturno bloqueada minutos.
            if (not report._lock_for_edit() or employee not in report.participant_ids
                    or str(report.reset_version) != kwargs.get("reset_version")):
                raise ValueError("El parte se ha restablecido o desasignado durante la subida.")
            if not report._portal_editable():
                raise ValueError("La hora de cierre ha llegado durante la subida.")
            existing = media_model.search([("report_id", "=", report.id)])
            if len(existing) >= MAX_FILES or size + sum(existing.mapped("size_bytes")) > MAX_TOTAL:
                raise ValueError("Has alcanzado el límite de adjuntos del parte.")
            created = media_model.create({
                "report_id": report.id, "name": name, "mimetype": mime,
                "size_bytes": size, "sha1": sha1.hexdigest(), "sha256": sha256.hexdigest(),
                "temp_key": key, "uploaded_by_id": employee.id,
            })
            report._touch_content(employee)
            return self._media_http_response({"ok": True, "media": {
                "id": created.id, "name": created.name, "size": created.size_bytes,
                "mimetype": created.mimetype, "state": created.state,
            }})
        except (ValueError, OSError) as exc:
            source.unlink(missing_ok=True)
            return self._media_http_response(_reply_error(str(exc)), 400)
        except Exception:
            source.unlink(missing_ok=True)
            raise

    @http.route("/hr_employee_portal/work_report/media/delete", type="json", auth="public")
    def media_delete(self, report_id=None, media_id=None, reset_version=None, expected=None):
        employee, err = self._employee_or_error()
        if err: return err
        report, err = self._editable_report(employee, report_id, lock=True, reset_version=reset_version)
        if err: return err
        if type(media_id) is not int or media_id <= 0:
            return _reply_error("Archivo no válido.")
        row = report.media_ids.filtered(lambda m: m.id == media_id)[:1]
        if not row:
            return _reply_error("El archivo no pertenece al parte.", "forbidden")
        if row.state not in ("pending", "error"):
            return _reply_error("El archivo ya no se puede eliminar desde el portal.")
        row.unlink()
        report._touch_content(employee)
        return {"ok": True}

    @http.route("/hr_employee_portal/work_report/media/view/<int:report_id>/<int:media_id>",
                type="http", auth="public", methods=["GET"], csrf=False)
    def media_view(self, report_id, media_id):
        employee = authorized_employee("work_report")
        if not employee or not request.env["hr.employee.portal.action"].sudo().employee_has_action(employee, "work_report"):
            return request.not_found()
        row = request.env["employee.work.report.media"].sudo().search([
            ("id", "=", media_id), ("report_id", "=", report_id),
            ("report_id.participant_ids", "in", [employee.id]),
        ], limit=1)
        if not row or not row.report_id._portal_editable() or not row.temp_key:
            return request.not_found()
        try:
            source = staging_path(request.env.cr.dbname, row.temp_key)
            if not source.is_file(): return request.not_found()
            stream = open(source, "rb")
        except (ValueError, OSError):
            return request.not_found()
        # Los formatos admitidos son solo multimedia; no SVG/HTML/scripts.
        return Response(
            wrap_file(request.httprequest.environ, stream), mimetype=row.mimetype,
            direct_passthrough=True, headers=[
                ("Content-Length", str(row.size_bytes)),
                ("Content-Disposition", "inline"), ("Cache-Control", "no-store, private"),
                ("X-Content-Type-Options", "nosniff"),
            ],
        )



# Datos enviados por el móvil: nunca se confía en un ID de empleado sin PIN.
MATERIAL_TEXT = {"code": 80, "partida": 80, "description": 300}
DELIVERY_TEXT = {"warehouse": 120, "number": 120, "withdrawn_by": 160, "reference": 160}


def _validated_row(data, text_fields, kind):
    if not isinstance(data, dict):
        return None, "Los datos de la línea no son válidos."
    allowed = set(text_fields)
    if kind == "material":
        allowed |= {"quantity", "origin", "unit"}
    if not set(data).issubset(allowed):
        return None, "El formulario contiene campos no permitidos."
    result = {}
    for key, max_length in text_fields.items():
        if key in data:
            value = data[key]
            if not isinstance(value, str) or len(value) > max_length:
                return None, "El texto de la línea no es válido."
            result[key] = value.strip() or False
    if kind == "material":
        if "origin" in data:
            if data["origin"] not in ("", "op", "al", "fg"):
                return None, "Origen de material no válido."
            result["origin"] = data["origin"] or False
        if "unit" in data:
            if data["unit"] not in ("ud", "m"):
                return None, "Unidad no válida."
            result["unit"] = data["unit"]
        if "quantity" in data:
            value = data["quantity"]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value <= 1000000:
                return None, "La cantidad debe ser mayor que cero."
            result["quantity"] = value
    return result, None


def _valid_signature(raw):
    if not isinstance(raw, str) or len(raw) > 450000:
        return False
    try:
        decoded = base64.b64decode(raw, validate=True)
    except (ValueError, binascii.Error):
        return False
    return 50 <= len(decoded) <= 320000 and decoded.startswith(b"\x89PNG\r\n\x1a\n")


# Se añaden rutas al controlador existente manteniendo el mismo contrato RPC.
