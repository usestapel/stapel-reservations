"""Free slots of one bookable over a date range — computed on read.

One query for the schedule, one for the holding reservations in the range;
no comm call (a bookable's owner being down never empties the calendar).
"""
from __future__ import annotations

import datetime as dt

from django.utils import timezone

from .. import slots
from ..errors import ERR_400_RANGE_EXCEEDS_HORIZON, ERR_400_SLOT_RANGE_INVALID
from ..models import HOLDING_STATUSES, Reservation
from . import ReservationsError
from . import schedules as schedule_service

#: Default range when the caller names none (spec A.3).
DEFAULT_RANGE_DAYS = 14


def occupancy(bookable_type: str, bookable_key: str, start: dt.datetime, end: dt.datetime,
              longest: dt.timedelta) -> slots.Occupancy:
    """Holding reservations that can overlap ``[start, end)``."""
    rows = Reservation.objects.filter(
        bookable_type=bookable_type,
        bookable_key=str(bookable_key),
        status__in=HOLDING_STATUSES,
        start__lt=end,
        start__gte=start - longest,
    ).values_list("start", "end")
    return slots.Occupancy(list(rows))


def _range(schedule: slots.EffectiveSchedule | None, start, end, now) -> tuple[dt.datetime, dt.datetime]:
    from ..conf import reservations_settings

    max_days = int(reservations_settings.MAX_SLOT_RANGE_DAYS)
    tz = schedule.tz if schedule is not None else dt.timezone.utc
    if start is None:
        today = now.astimezone(tz).date()
        start = dt.datetime.combine(today, dt.time.min).replace(tzinfo=tz).astimezone(slots.UTC)
    defaulted_end = end is None
    if defaulted_end:
        end = start + dt.timedelta(days=DEFAULT_RANGE_DAYS)
    if end <= start or end - start > dt.timedelta(days=max_days):
        raise ReservationsError(400, ERR_400_SLOT_RANGE_INVALID, {"max_days": max_days})
    if schedule is not None:
        horizon_end = slots.offered_window(schedule, now)[1]
        if defaulted_end:
            end = max(start, min(end, horizon_end))
        elif start >= horizon_end or end > horizon_end + dt.timedelta(days=1):
            raise ReservationsError(
                400, ERR_400_RANGE_EXCEEDS_HORIZON, {"horizon_days": schedule.horizon_days}
            )
    return start, end


def slots_for(bookable_type: str, bookable_key: str, start=None, end=None, now=None) -> dict:
    """The complete slot list for the range (no pagination: it is bounded)."""
    schedule_service.require_type(bookable_type)
    now = now or timezone.now()
    schedule = schedule_service.effective(bookable_type, bookable_key)
    start, end = _range(schedule, start, end, now)
    result = {
        "bookable_type": bookable_type,
        "bookable_key": str(bookable_key),
        "timezone": schedule.timezone if schedule else "UTC",
        "duration_minutes": schedule.duration_minutes if schedule else 0,
        "slots": [],
        "truncated": False,
    }
    if schedule is None:
        return result
    grid = slots.slots_between(schedule, start, end)
    if not grid:
        return result
    duration = dt.timedelta(minutes=schedule.duration_minutes)
    taken = occupancy(bookable_type, bookable_key, grid[0].start, grid[-1].end,
                      longest=max(duration, dt.timedelta(days=1)))
    lead_from, horizon_end = slots.offered_window(schedule, now)
    for slot in grid:
        available = max(schedule.capacity - taken.holders(slot.start, slot.end), 0)
        result["slots"].append({
            "start": slot.start,
            "end": slot.end,
            "capacity": schedule.capacity,
            "available": available,
            "bookable": available > 0 and lead_from <= slot.start < horizon_end,
        })
    return result
