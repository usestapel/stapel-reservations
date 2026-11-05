"""Dates the tests book on, relative to the real clock.

The default schedule is weekdays 09:00-18:00 UTC, one-hour slots, 60 min
lead time, 60 days horizon, 1440 min cancellation window.
"""
import datetime as dt
import uuid

UTC = dt.timezone.utc
V1 = "/reservations/api/v1"


def weekday_ahead(min_days: int = 3) -> dt.date:
    """The first Monday-Friday date at least *min_days* from today (UTC)."""
    day = dt.datetime.now(UTC).date() + dt.timedelta(days=min_days)
    while day.weekday() >= 5:
        day += dt.timedelta(days=1)
    return day


def at(day: dt.date, hour: int, minute: int = 0) -> dt.datetime:
    return dt.datetime(day.year, day.month, day.day, hour, minute, tzinfo=UTC)


def slots_url(key, bookable_type="room"):
    return f"{V1}/bookables/{bookable_type}/{key}/slots/"


def schedule_url(key, bookable_type="room"):
    return f"{V1}/bookables/{bookable_type}/{key}/schedule/"


def book_body(key, start, *, idempotency_key=None, bookable_type="room", **extra):
    return {
        "idempotency_key": str(idempotency_key or uuid.uuid4()),
        "bookable_type": bookable_type,
        "bookable_key": str(key),
        "start": start.isoformat(),
        "contact": {"name": "Ann", "phone": "+1 555 0100"},
        **extra,
    }


def book(client, key, start, **kwargs):
    return client.post(f"{V1}/reservations/", book_body(key, start, **kwargs), format="json")


def schedule_body(**overrides):
    body = {
        "timezone": "UTC",
        "duration_minutes": 60,
        "slot_step_minutes": 60,
        "capacity": 1,
        "lead_time_minutes": 60,
        "horizon_days": 60,
        "cancel_before_minutes": 1440,
        "rules": [{"weekday": d, "start_local": "09:00", "end_local": "18:00"} for d in range(5)],
        "exceptions": [],
    }
    body.update(overrides)
    return body
