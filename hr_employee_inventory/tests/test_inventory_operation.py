"""Pruebas que se pueden ejecutar en una base Odoo 18 con --test-enable."""

from odoo.tests.common import TransactionCase
from odoo.exceptions import ValidationError


class TestPortalInventory(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.location = cls.env["stock.warehouse"].search([], limit=1).lot_stock_id
        if not cls.location:
            raise AssertionError("Se necesita un almacén de pruebas con ubicación Stock")
        cls.env["ir.config_parameter"].sudo().set_param(
            "hr_employee_inventory.base_location_id", str(cls.location.id)
        )
        cls.product = cls.env["product.product"].create({
            "name": "Prueba Inventario Portal",
            "default_code": "TEST-PORTAL-INV-01",
            "type": "consu",
            "is_storable": True,
            "tracking": "none",
        })
        cls.employee = cls.env["hr.employee"].create({"name": "Operario inventario de prueba"})

    def test_increase_stock_once_even_if_confirmed_twice(self):
        q = self.env["stock.quant"].sudo()
        before = q._get_available_quantity(self.product, self.location, allow_negative=True)
        operation = self.env["hr.employee.inventory.operation"].sudo().create({
            "employee_id": self.employee.id,
        })
        lines = [{
            "product_id": self.product.id,
            "location_id": self.location.id,
            "quantity": 3,
        }]
        one = operation.action_apply_portal(self.employee, lines)
        two = operation.action_apply_portal(self.employee, lines)
        after = q._get_available_quantity(self.product, self.location, allow_negative=True)
        self.assertFalse(one["already_done"])
        self.assertTrue(two["already_done"])
        self.assertAlmostEqual(after - before, 3, places=5)
        self.assertEqual(len(operation.stock_move_ids), 1)
        self.assertEqual(operation.stock_move_ids.state, "done")

    def test_unauthorized_location_rejected(self):
        extra = self.env["stock.location"].sudo().create({
            "name": "Ubicación de prueba no autorizada",
            "location_id": self.location.id,
            "usage": "internal",
        })
        operation = self.env["hr.employee.inventory.operation"].sudo().create({
            "employee_id": self.employee.id,
        })
        with self.assertRaises(ValidationError):
            operation._normalized_lines([{
                "product_id": self.product.id,
                "location_id": extra.id,
                "quantity": 1,
            }], self.location)
