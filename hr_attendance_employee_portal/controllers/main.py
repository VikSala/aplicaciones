"""Portal personal. Todos los RPC publicos requieren URL personal y, tras login, PIN.

No utiliza /hr_attendance/manual_selection para validar el PIN: esa ruta ficha.
"""

import hashlib
import hmac
import time
from datetime import timedelta

from odoo import http, fields
from odoo.http import request

SESSION_KEY = "hr_employee_portal_auth"
SESSION_TTL_SECONDS = 30 * 60
MAX_PIN_ATTEMPTS = 5
PIN_LOCK_MINUTES = 15


def personal_employee(token):
    """Una URL de quiosco de empresa NO sirve para autenticar empleados aqui."""
    if not isinstance(token, str) or len(token) != 32:
        return request.env["hr.employee"].sudo().browse()
    return request.env["hr.employee"].sudo().search(
        [("employee_kiosk_key", "=", token), ("allow_kiosk_access", "=", True)],
        limit=1,
    )


def authorized_employee(action=None):
    """Revalida identidad, expiración y autorización de acción en cada RPC.

    El PIN se introduce una vez por sesión personal, pero no concede permisos
    sobre departamentos/tarjetas que el empleado no tenga autorizados.
    """
    session_info = request.session.get(SESSION_KEY) or {}
    if not isinstance(session_info, dict):
        return request.env["hr.employee"].sudo().browse()
    try:
        employee_id = int(session_info["employee_id"])
        expires_at = int(session_info["expires_at"])
    except (KeyError, TypeError, ValueError):
        return request.env["hr.employee"].sudo().browse()
    if expires_at <= time.time():
        request.session.pop(SESSION_KEY, None)
        return request.env["hr.employee"].sudo().browse()
    employee = request.env["hr.employee"].sudo().browse(employee_id).exists()
    if not employee or not employee.allow_kiosk_access or not employee.employee_kiosk_key:
        return request.env["hr.employee"].sudo().browse()
    key_hash = hashlib.sha256(employee.employee_kiosk_key.encode()).hexdigest()
    if not hmac.compare_digest(str(session_info.get("key_hash", "")), key_hash):
        request.session.pop(SESSION_KEY, None)
        return request.env["hr.employee"].sudo().browse()
    # El PIN identifica al empleado durante la sesión, NO autoriza por sí
    # solo todas las tarjetas. Comprobar cada acción en cada petición.
    if action is not None and not request.env["hr.employee.portal.action"].sudo().employee_has_action(employee, action):
        return request.env["hr.employee"].sudo().browse()
    # Caducidad por inactividad, sin guardar PIN ni token en la sesion.
    session_info["expires_at"] = int(time.time()) + SESSION_TTL_SECONDS
    request.session[SESSION_KEY] = session_info
    return employee


class EmployeePortal(http.Controller):
    @http.route("/hr_employee_portal/branding", type="json", auth="public")
    def portal_branding(self, token=None):
        """Identifica solo si el quiosco abierto usa un enlace personal válido."""
        employee = personal_employee(token)
        if not employee:
            return {"is_personal": False}
        # El token personal ya permite visualizar la ficha de este empleado
        # en el quiosco. No se transmite ni valida el PIN en esta ruta.
        return {
            "is_personal": True,
            "employee_id": employee.id,
            "employee_name": employee.name,
            "cards": request.env["hr.employee.portal.action"].sudo().employee_cards(employee),
        }

    @http.route("/hr_employee_portal/identity", type="json", auth="public")
    def portal_identity(self, token=None, employee_id=None):
        employee = personal_employee(token)
        if not employee:
            return {"is_personal": False}
        try:
            requested_id = int(employee_id)
        except (TypeError, ValueError):
            return {"is_personal": False}
        if employee.id != requested_id:
            return {"is_personal": False}
        return {
            "is_personal": True,
            "employee_name": employee.name,
            "cards": request.env["hr.employee.portal.action"].sudo().employee_cards(employee),
        }

    @http.route("/hr_employee_portal/session_status", type="json", auth="public")
    def portal_session_status(self, token=None, employee_id=None, action=None):
        """Sesión compartida entre tarjetas, nunca compartida entre empleados.

        Se comprueban URL, empleado, caducidad y autorización por departamento.
        No basta con que el navegador marque localmente la sesión como activa.
        """
        employee = personal_employee(token)
        try:
            matches = bool(employee and employee.id == int(employee_id))
        except (ValueError, TypeError):
            matches = False
        if not matches:
            return {"ok": False, "code": "pin_required"}
        if action is not None and not request.env["hr.employee.portal.action"].sudo().employee_has_action(employee, action):
            return {"ok": False, "code": "forbidden", "message": "Tu departamento no tiene acceso a esta función."}
        authenticated = authorized_employee(action=action)
        if not authenticated or authenticated.id != employee.id:
            return {"ok": False, "code": "pin_required"}
        return {"ok": True, "employee_id": employee.id}

    @http.route("/hr_employee_portal/authenticate", type="json", auth="public")
    def portal_authenticate(self, token=None, employee_id=None, pin=None, action="work_report"):
        employee = personal_employee(token)
        try:
            employee_matches = employee and employee.id == int(employee_id)
        except (TypeError, ValueError):
            employee_matches = False
        if not employee_matches:
            return {"ok": False, "message": "Enlace personal no valido."}
        if not request.env["hr.employee.portal.action"].sudo().employee_has_action(employee, action) or action == "attendance":
            request.session.pop(SESSION_KEY, None)
            return {"ok": False, "message": "No tienes acceso a esta acción desde tu departamento."}
        if not isinstance(pin, str) or not (1 <= len(pin) <= 32):
            return {"ok": False, "message": "Introduce tu PIN."}

        # Bloquea esta fila mientras se verifican y actualizan los intentos para
        # impedir peticiones simultaneas que eviten el contador.
        request.env.cr.execute(
            "SELECT id FROM hr_employee WHERE id = %s FOR UPDATE", [employee.id]
        )
        employee.invalidate_recordset(["portal_pin_failed_attempts", "portal_pin_locked_until"])
        now = fields.Datetime.now()
        if employee.portal_pin_locked_until and employee.portal_pin_locked_until > now:
            return {"ok": False, "message": "PIN bloqueado temporalmente. Intentalo mas tarde."}

        # Incluso si la empresa desactiva el PIN para fichar, el portal lo exige.
        valid = bool(employee.pin) and hmac.compare_digest(str(employee.pin), pin)
        if not valid:
            failed = employee.portal_pin_failed_attempts + 1
            vals = {"portal_pin_failed_attempts": failed}
            if failed >= MAX_PIN_ATTEMPTS:
                vals.update({
                    "portal_pin_locked_until": now + timedelta(minutes=PIN_LOCK_MINUTES),
                    "portal_pin_failed_attempts": 0,
                })
            employee.write(vals)
            request.session.pop(SESSION_KEY, None)
            return {"ok": False, "message": "PIN incorrecto o no configurado."}

        employee.write({"portal_pin_failed_attempts": 0, "portal_pin_locked_until": False})
        request.session[SESSION_KEY] = {
            "employee_id": employee.id,
            # Sesión de empleado, válida para cualquier acción permitida.
            # Las autorizaciones se recalculan en cada RPC de cada módulo.
            "key_hash": hashlib.sha256(token.encode()).hexdigest(),
            "expires_at": int(time.time()) + SESSION_TTL_SECONDS,
        }
        return {"ok": True, "employee_name": employee.name}

    @http.route("/hr_employee_portal/logout", type="json", auth="public")
    def portal_logout(self):
        request.session.pop(SESSION_KEY, None)
        return {"ok": True}


# Las URLs personales son permanentes mientras no se revoque el token. La
# respuesta HTML no debe quedar cacheada: así al reabrir el MISMO enlace se
# obtienen los bundles/versiones de assets que Odoo publica tras actualizar.
# Los recursos estáticos conservan la estrategia estándar de checksum de Odoo.
from odoo.addons.hr_attendance_employee_allow_kiosk_custom.controllers.main import (  # noqa: E402
    HrAttendance as EmployeeKioskBase,
)


class EmployeePersonalKioskCache(EmployeeKioskBase):
    @http.route()
    def open_kiosk_mode(self, token, from_trial_mode=False):
        response = super().open_kiosk_mode(token, from_trial_mode=from_trial_mode)
        if self._get_employee_from_kiosk_token(token) and hasattr(response, "headers"):
            response.headers["Cache-Control"] = "private, no-store, max-age=0"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"
        return response
