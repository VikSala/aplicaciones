from odoo.tests.common import TransactionCase


class TestPortalActions(TransactionCase):
    def setUp(self):
        super().setUp()
        self.actions = self.env["hr.employee.portal.action"]
        self.tech = self.env["hr.department"].create({"name": "Técnico Test Portal"})
        self.storage = self.env["hr.department"].create({"name": "Almacén Test Portal"})
        self.action = self.actions.create({
            "code": "test_card_department",
            "name": "Prueba tarjeta departamento",
            "department_ids": [(6, 0, [self.tech.id])],
        })
        self.employee = self.env["hr.employee"].create({
            "name": "Empleado Prueba Portal",
            "department_id": self.tech.id,
            "allow_kiosk_access": True,
        })

    def test_only_assigned_department_sees_card(self):
        self.assertTrue(self.actions.employee_has_action(self.employee, self.action.code))
        self.assertIn(self.action.code, [c["code"] for c in self.actions.employee_cards(self.employee)])
        self.employee.department_id = self.storage
        self.assertFalse(self.actions.employee_has_action(self.employee, self.action.code))
        self.assertNotIn(self.action.code, [c["code"] for c in self.actions.employee_cards(self.employee)])

    def test_no_department_attendance_still_available(self):
        self.employee.department_id = False
        self.assertTrue(self.actions.employee_has_action(self.employee, "attendance"))
        self.assertFalse(self.actions.employee_has_action(self.employee, self.action.code))
        self.assertEqual(self.actions.employee_cards(self.employee), [])

    def test_disable_action_or_kiosk_restricts_access(self):
        self.action.active = False
        self.assertFalse(self.actions.employee_has_action(self.employee, self.action.code))
        self.action.active = True
        self.employee.allow_kiosk_access = False
        self.assertFalse(self.actions.employee_has_action(self.employee, self.action.code))
        self.assertFalse(self.actions.employee_has_action(self.employee, "attendance"))
