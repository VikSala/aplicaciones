"""Pruebas de sesión compartida entre tarjetas (ejecutar dentro de Odoo)."""

import hashlib
import time
from types import SimpleNamespace
from unittest.mock import patch

from odoo.tests.common import TransactionCase

from odoo.addons.hr_attendance_employee_portal.controllers import main as portal_controller


class TestPortalSession(TransactionCase):
    def setUp(self):
        super().setUp()
        self.department = self.env["hr.department"].create({"name": "Departamento Portal Sesión"})
        self.work_card = self.env["hr.employee.portal.action"].create({
            "code": "work_report_session_test", "name": "Trabajos prueba",
            "department_ids": [(6, 0, [self.department.id])],
        })
        self.inventory_card = self.env["hr.employee.portal.action"].create({
            "code": "inventory_session_test", "name": "Inventario prueba",
            "department_ids": [(6, 0, [self.department.id])],
        })
        self.token = "e" * 32
        self.employee = self.env["hr.employee"].sudo().create({
            "name": "Empleado Sesión Portal", "department_id": self.department.id,
            "allow_kiosk_access": True, "employee_kiosk_key": self.token,
        })
        self.session = {
            portal_controller.SESSION_KEY: {
                "employee_id": self.employee.id,
                "action": self.work_card.code,  # Compatibilidad con sesiones previas
                "key_hash": hashlib.sha256(self.token.encode()).hexdigest(),
                "expires_at": int(time.time()) + 600,
            },
        }
        self.request_fake = SimpleNamespace(env=self.env, session=self.session)

    def _authorize(self, action):
        with patch.object(portal_controller, "request", self.request_fake):
            return portal_controller.authorized_employee(action=action)

    def test_one_pin_session_can_access_multiple_allowed_cards(self):
        self.assertEqual(self._authorize(self.work_card.code), self.employee)
        self.assertEqual(self._authorize(self.inventory_card.code), self.employee)
        self.assertNotIn("pin", self.session[portal_controller.SESSION_KEY])

    def test_department_change_revokes_card_access(self):
        self.assertTrue(self._authorize(self.work_card.code))
        self.employee.department_id = False
        self.assertFalse(self._authorize(self.work_card.code))
        # La sesión no se invalida por cambiar de departamento: el empleado
        # podría acceder a otra tarjeta que siga permitida, si la hubiera.
        self.assertTrue(self._authorize(None))

    def test_token_revocation_invalidates_session(self):
        self.employee.employee_kiosk_key = "a" * 32
        self.assertFalse(self._authorize(self.work_card.code))
        self.assertNotIn(portal_controller.SESSION_KEY, self.session)

    def test_expired_session_requires_pin(self):
        self.session[portal_controller.SESSION_KEY]["expires_at"] = int(time.time()) - 1
        self.assertFalse(self._authorize(self.work_card.code))
        self.assertNotIn(portal_controller.SESSION_KEY, self.session)

    def test_session_status_keeps_pin_across_card_changes(self):
        controller = portal_controller.EmployeePortal()
        with patch.object(portal_controller, "request", self.request_fake):
            first = controller.portal_session_status(
                token=self.token, employee_id=self.employee.id, action=self.work_card.code,
            )
            second = controller.portal_session_status(
                token=self.token, employee_id=self.employee.id, action=self.inventory_card.code,
            )
        self.assertTrue(first["ok"])
        self.assertTrue(second["ok"])

    def test_session_status_does_not_authorize_another_employee(self):
        other = self.env["hr.employee"].sudo().create({
            "name": "Empleado Diferente", "department_id": self.department.id,
            "allow_kiosk_access": True, "employee_kiosk_key": "f" * 32,
        })
        with patch.object(portal_controller, "request", self.request_fake):
            status = portal_controller.EmployeePortal().portal_session_status(
                token=other.employee_kiosk_key, employee_id=other.id,
                action=self.work_card.code,
            )
        self.assertFalse(status["ok"])
        self.assertEqual(status["code"], "pin_required")
