from datetime import date, timedelta

from odoo.tests import TransactionCase

from ..models.maintenance_rules import get_maintenance_triggers


class TestMaintenanceRules(TransactionCase):
    def test_itv_trigger_starts_at_fifteen_days(self):
        today = date(2026, 11, 5)
        self.assertEqual(len(get_maintenance_triggers(today, today + timedelta(days=15), 0, 0)), 1)
        self.assertFalse(get_maintenance_triggers(today, today + timedelta(days=16), 0, 0))
        self.assertEqual(get_maintenance_triggers(today, today - timedelta(days=3), 0, 0)[0]['days_remaining'], -3)

    def test_oil_exceeds_target_strictly(self):
        today = date(2026, 11, 5)
        self.assertFalse(get_maintenance_triggers(today, False, 10000, 10000))
        self.assertEqual(get_maintenance_triggers(today, False, 10000, 10001)[0]['type'], 'oil')
        self.assertFalse(get_maintenance_triggers(today, False, 0, 10001))

    def test_both_at_same_time(self):
        today = date(2026, 11, 5)
        self.assertEqual(len(get_maintenance_triggers(today, today, 10000, 12000)), 2)
