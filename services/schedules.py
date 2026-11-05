"""Schedules: the saved one, the default, and the provider's upsert.

Reads never call the resolver: a schedule is keyed on the opaque bookable
pair. Only the upsert asks the resolver, to learn the provider
(``seller_id``) it must check the caller against.
"""
from __future__ import annotations

import logging

from django.db import IntegrityError, transaction

from .. import registry, slots
from ..errors import (
    ERR_400_BOOKABLE_TYPE_UNKNOWN,
    ERR_400_BOOKABLE_UNKNOWN,
    ERR_400_SCHEDULE_INVALID_TIMEZONE,
    ERR_400_SCHEDULE_RULES_OVERLAP,
    ERR_404_BOOKABLE_NOT_FOUND,
    ERR_503_BOOKABLE_UNAVAILABLE,
)
from ..models import Schedule, ScheduleException
from . import ReservationsError

logger = logging.getLogger(__name__)

#: Schedule fields that are plain integers, in response order.
INT_FIELDS = (
    "duration_minutes",
    "slot_step_minutes",
    "capacity",
    "lead_time_minutes",
    "horizon_days",
    "cancel_before_minutes",
)

_SLUG_TO_KEY = {
    "schedule_invalid_timezone": ERR_400_SCHEDULE_INVALID_TIMEZONE,
    "schedule_rules_overlap": ERR_400_SCHEDULE_RULES_OVERLAP,
}


def require_type(bookable_type: str) -> None:
    if not registry.is_registered(bookable_type):
        raise ReservationsError(400, ERR_400_BOOKABLE_TYPE_UNKNOWN)


def build(values: dict, exceptions=None) -> slots.EffectiveSchedule:
    """Validate a schedule dict into the time model (ScheduleInvalid on refusal)."""
    slots.zone(values["timezone"])
    return slots.EffectiveSchedule(
        timezone=values["timezone"],
        weekly=slots.weekly_from_rules(values.get("rules") or []),
        exceptions={
            item["date"]: slots.windows_from_list(item.get("windows") or [])
            for item in exceptions or []
        },
        **{name: int(values[name]) for name in INT_FIELDS},
    )


def default_values() -> dict:
    from ..conf import DEFAULT_SCHEDULE_VALUE, reservations_settings

    configured = reservations_settings.DEFAULT_SCHEDULE or {}
    return {**DEFAULT_SCHEDULE_VALUE, **configured}


def default_schedule() -> slots.EffectiveSchedule | None:
    """The default schedule, or ``None`` when DEFAULT_SCHEDULE_ENABLED is off."""
    from ..conf import reservations_settings

    if not reservations_settings.DEFAULT_SCHEDULE_ENABLED:
        return None
    return build(default_values())


def _row_values(row: Schedule) -> dict:
    return {"timezone": row.timezone, "rules": row.rules, **{n: getattr(row, n) for n in INT_FIELDS}}


def _row_exceptions(row: Schedule) -> list[dict]:
    return [{"date": e.date, "windows": e.windows} for e in row.exceptions.all()]


def from_row(row: Schedule | None) -> slots.EffectiveSchedule | None:
    """The schedule a row offers: its own when explicit, else the default."""
    if row is None or not row.explicit:
        return default_schedule()
    return build(_row_values(row), _row_exceptions(row))


def find(bookable_type: str, bookable_key: str) -> Schedule | None:
    return (
        Schedule.objects.prefetch_related("exceptions")
        .filter(bookable_type=bookable_type, bookable_key=str(bookable_key))
        .first()
    )


def effective(bookable_type: str, bookable_key: str) -> slots.EffectiveSchedule | None:
    return from_row(find(bookable_type, bookable_key))


def view(bookable_type: str, bookable_key: str) -> dict:
    """The schedule as the API shows it; never 404 (the page must render)."""
    require_type(bookable_type)
    row = find(bookable_type, bookable_key)
    if row is not None and row.explicit:
        values, exceptions, exists = _row_values(row), _row_exceptions(row), True
    else:
        values, exceptions, exists = default_values(), [], False
    return {**values, "exceptions": exceptions, "exists": exists}


def locked(bookable_type: str, bookable_key: str) -> Schedule:
    """The bookable's schedule row, locked for this transaction.

    A bookable that still offers the default gets an implicit row
    (``explicit=False``) here: the lock needs a row, and the row is what
    serialises every writer of one resource.
    """
    key = str(bookable_key)
    row = Schedule.objects.select_for_update().filter(bookable_type=bookable_type, bookable_key=key).first()
    if row is not None:
        return row
    try:
        with transaction.atomic():
            Schedule.objects.create(bookable_type=bookable_type, bookable_key=key, explicit=False)
    except IntegrityError:
        pass  # a concurrent writer created it between our read and insert
    return Schedule.objects.select_for_update().get(bookable_type=bookable_type, bookable_key=key)


def resolve_bookable(bookable_type: str, bookable_key: str) -> registry.Resolved:
    """The resolver's answer, or the refusal the API gives for its absence."""
    try:
        item = registry.resolve_one(bookable_type, bookable_key)
    except registry.UnknownBookableType:
        raise ReservationsError(400, ERR_400_BOOKABLE_TYPE_UNKNOWN) from None
    except registry.ResolverUnavailable:
        logger.warning("reservations: resolver for %r unavailable", bookable_type, exc_info=True)
        raise ReservationsError(503, ERR_503_BOOKABLE_UNAVAILABLE) from None
    if item is None:
        raise ReservationsError(400, ERR_400_BOOKABLE_UNKNOWN)
    return item


def guest_refusal(user) -> ReservationsError | None:
    """A guest session is never a provider: core's predicate, this module's key."""
    from types import SimpleNamespace

    from stapel_core.django.api.permissions import IsNotAnonymousUser

    from ..errors import ERR_403_PROVIDER_REQUIRES_ACCOUNT

    if IsNotAnonymousUser().has_permission(SimpleNamespace(user=user), None):
        return None
    return ReservationsError(403, ERR_403_PROVIDER_REQUIRES_ACCOUNT)


def require_account(user) -> None:
    refusal = guest_refusal(user)
    if refusal is not None:
        raise refusal


def is_staff(user) -> bool:
    from types import SimpleNamespace

    from stapel_core.django.api.permissions import IsStaffUser

    return bool(IsStaffUser().has_permission(SimpleNamespace(user=user), None))


def upsert(user, bookable_type: str, bookable_key: str, data: dict) -> dict:
    """Create or replace a bookable's schedule (its provider or staff only).

    A caller who is neither the bookable's ``seller_id`` nor staff gets a 404:
    a foreign schedule looks absent.
    """
    require_account(user)
    require_type(bookable_type)
    item = resolve_bookable(bookable_type, bookable_key)
    if str(user.pk) != item.seller_id and not is_staff(user):
        raise ReservationsError(404, ERR_404_BOOKABLE_NOT_FOUND)
    exceptions = data.get("exceptions") or []
    try:
        build(data, exceptions)
    except slots.ScheduleInvalid as exc:
        raise ReservationsError(400, _SLUG_TO_KEY[exc.key], {"detail": str(exc)}) from None
    with transaction.atomic():
        row = locked(bookable_type, bookable_key)
        row.explicit = True
        row.owner_id = item.seller_id
        row.timezone = data["timezone"]
        row.rules = [
            {"weekday": int(r["weekday"]), "start_local": r["start_local"], "end_local": r["end_local"]}
            for r in data.get("rules") or []
        ]
        for name in INT_FIELDS:
            setattr(row, name, int(data[name]))
        row.save()
        row.exceptions.all().delete()
        ScheduleException.objects.bulk_create([
            ScheduleException(
                schedule=row,
                date=item_["date"],
                windows=[
                    {"start_local": w["start_local"], "end_local": w["end_local"]}
                    for w in item_.get("windows") or []
                ],
            )
            for item_ in exceptions
        ])
    return view(bookable_type, bookable_key)
