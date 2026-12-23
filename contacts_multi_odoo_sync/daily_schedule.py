"""One local wall-clock slot per day. Odoo stores datetimes as naive UTC."""
from datetime import datetime, time, timedelta
from math import isfinite

import pytz


DEFAULT_TZ = 'Europe/Madrid'


def clock_minutes(hour):
    if not isfinite(hour) or not 0 <= hour < 24 or round(hour * 60) >= 1440:
        raise ValueError('La hora diaria debe estar entre 00:00 y 23:59.')
    return round(hour * 60)


def _slot(zone, day, minutes):
    wall = datetime.combine(day, time(*divmod(minutes, 60)))
    while True:
        try:
            local = zone.localize(wall, is_dst=None)
        except pytz.NonExistentTimeError:
            # When the clock jumps forward, use the first real minute after the gap.
            wall += timedelta(minutes=1)
            continue
        except pytz.AmbiguousTimeError:
            # The first occurrence is the only slot on a day with a repeated hour.
            local = min(zone.localize(wall, is_dst=flag) for flag in (True, False))
        return local.astimezone(pytz.UTC).replace(tzinfo=None)


def next_daily(now, hour, timezone, last_auto_at=False):
    """Return the next future slot, skipping days already used by an automatic run."""
    zone = pytz.timezone(timezone or DEFAULT_TZ)
    minutes = clock_minutes(hour)
    day = pytz.UTC.localize(now).astimezone(zone).date()
    if last_auto_at:
        last_day = pytz.UTC.localize(last_auto_at).astimezone(zone).date()
        day = max(day, last_day + timedelta(days=1))
    result = _slot(zone, day, minutes)
    if result <= now:
        result = _slot(zone, day + timedelta(days=1), minutes)
    return result
