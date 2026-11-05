"""Pure-Python maintenance trigger rules, separate from the Odoo ORM.

An unset target (False, None or zero) does not trigger an alert.
ITV includes dates in the past; oil is STRICTLY greater than the target.
"""

from datetime import timedelta


def get_maintenance_triggers(today, itv_date, oil_target, last_odometer):
    """Return a list of trigger descriptors (possibly both at once)."""
    triggers = []
    if itv_date and itv_date <= today + timedelta(days=15):
        triggers.append({
            "type": "itv",
            "days_remaining": (itv_date - today).days,
            "date": itv_date.isoformat(),
        })
    if oil_target and oil_target > 0 and last_odometer > oil_target:
        triggers.append({
            "type": "oil",
            "target": oil_target,
            "current": last_odometer,
        })
    return triggers
