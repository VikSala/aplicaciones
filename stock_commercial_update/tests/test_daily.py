"""Calendar tests that also work outside an Odoo server."""
import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path

if __package__:
    from ..daily_schedule import clock_minutes, next_daily
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from daily_schedule import clock_minutes, next_daily


class DailyTests(unittest.TestCase):
    def test_midnight_and_last_minute(self):
        self.assertEqual(clock_minutes(0), 0)
        self.assertEqual(clock_minutes(23 + 59 / 60), 1439)
        self.assertEqual(next_daily(datetime(2026, 12, 31, 22, 59), 0, 'Europe/Madrid'),
                         datetime(2026, 12, 31, 23))

    def test_reject_invalid_hours(self):
        for hour in [-1, -0.001, 23.999, 24, 26, float('inf'), float('nan'), 1e308]:
            with self.subTest(hour=hour), self.assertRaises(ValueError):
                clock_minutes(hour)

    def test_activate_and_change_hour(self):
        now = datetime(2026, 12, 23, 8, 15, 2)
        self.assertEqual(next_daily(now, 10.5, 'Europe/Madrid'), datetime(2026, 12, 23, 9, 30))
        self.assertEqual(next_daily(now, 8.5, 'Europe/Madrid'), datetime(2026, 12, 24, 7, 30))
        self.assertEqual(next_daily(now, 9.25, 'Europe/Madrid'), datetime(2026, 12, 24, 8, 15))

    def test_runner_zone_and_fallback(self):
        now = datetime(2026, 7, 15)
        self.assertEqual(next_daily(now, 8, False), datetime(2026, 7, 15, 6))
        self.assertEqual(next_daily(now, 8, 'UTC'), datetime(2026, 7, 15, 8))
        self.assertEqual(next_daily(now, 8, 'Atlantic/Canary'), datetime(2026, 7, 15, 7))

    def test_local_day_already_used_after_rescheduling(self):
        now = datetime(2026, 12, 23, 12)
        last = datetime(2026, 12, 22, 23, 15)
        self.assertEqual(next_daily(now, 20, 'Europe/Madrid', last), datetime(2026, 12, 24, 19))

    def test_late_run_no_drift_or_catchup_burst(self):
        now = datetime(2026, 7, 15, 7, 15, 42)
        self.assertEqual(next_daily(now, 12.5, 'Europe/Madrid', now), datetime(2026, 7, 16, 10, 30))
        self.assertEqual(next_daily(now, 4.5, 'Europe/Madrid', now), datetime(2026, 7, 16, 2, 30))

    def test_spring_gap(self):
        start = datetime(2026, 3, 29)
        slot = next_daily(start, 2.5, 'Europe/Madrid')
        self.assertEqual(slot, datetime(2026, 3, 29, 1))
        self.assertEqual(next_daily(slot, 2.5, 'Europe/Madrid', slot), datetime(2026, 3, 30, 0, 30))

    def test_autumn_fold_only_first_occurrence(self):
        start = datetime(2026, 10, 25)
        slot = next_daily(start, 2.5, 'Europe/Madrid')
        self.assertEqual(slot, datetime(2026, 10, 25, 0, 30))
        self.assertEqual(next_daily(slot + timedelta(minutes=45), 2.5, 'Europe/Madrid'),
                         datetime(2026, 10, 26, 1, 30))

    def test_calendar_year_without_drift(self):
        prev = datetime(2026, 1, 1, 7, 15)
        intervals = []
        for _ in range(365):
            slot = next_daily(prev + timedelta(seconds=34), 8.25, 'Europe/Madrid', prev)
            self.assertEqual(slot.date(), prev.date() + timedelta(days=1))
            self.assertEqual(slot.minute, 15)
            intervals.append((slot - prev).total_seconds() / 3600)
            prev = slot
        self.assertEqual(intervals.count(23), 1)
        self.assertEqual(intervals.count(25), 1)
        self.assertEqual(intervals.count(24), 363)


if __name__ == '__main__':
    unittest.main()
