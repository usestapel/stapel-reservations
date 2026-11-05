"""Booking: the one call that turns a slot into a reservation.

1. Guest wall (``BOOKING_REQUIRES_ACCOUNT``), then replay: the same
   ``(customer, idempotency_key)`` returns the same reservation.
2. The bookable is resolved OUTSIDE the transaction (no lock waits on the
   network): unknown 400, unavailable 409, unreachable 503 — never a guess.
3. Under ``select_for_update()`` on the bookable's ``Schedule`` row: the slot
   is checked against the grid, the holders overlapping it are re-counted,
   and the reservation, its idempotency row, the ``booked`` fact and the
   payment start are written — one transaction. The schedule row lock
   serialises exactly the writers of one resource, so two customers racing
   for the last seat end as one 201 and one ``error.409.slot_full``.
"""
from __future__ import annotations

import datetime as dt
import logging
import secrets
from dataclasses import dataclass

from django.db import IntegrityError, transaction
from django.utils import timezone
from stapel_core.comm import mutate_and_emit

from .. import money, slots
from ..errors import (
    ERR_400_START_IN_PAST,
    ERR_400_START_NOT_ON_GRID,
    ERR_403_BOOKING_REQUIRES_ACCOUNT,
    ERR_409_BOOKABLE_UNAVAILABLE,
    ERR_409_SLOT_FULL,
    ERR_409_SLOT_NOT_OFFERED,
    ERR_429_TOO_MANY_ACTIVE_RESERVATIONS,
)
from ..models import (
    HOLDING_STATUSES,
    BookingAttempt,
    PaymentStatus,
    Reservation,
    ReservationStatus,
)
from . import ReservationsError, events
from . import schedules as schedule_service
from .availability import occupancy

logger = logging.getLogger(__name__)

_NUMBER_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"
_NUMBER_ATTEMPTS = 8


@dataclass
class Contact:
    """Validated contact snapshot."""

    name: str
    phone: str
    email: str = ""


def requires_account_refusal(user) -> ReservationsError | None:
    """The guest wall: core's predicate, this module's switch and error key."""
    from types import SimpleNamespace

    from stapel_core.django.api.permissions import IsNotAnonymousUser

    from ..conf import reservations_settings

    if not reservations_settings.BOOKING_REQUIRES_ACCOUNT:
        return None
    if IsNotAnonymousUser().has_permission(SimpleNamespace(user=user), None):
        return None
    return ReservationsError(403, ERR_403_BOOKING_REQUIRES_ACCOUNT)


def new_number(today: dt.date | None = None) -> str:
    day = (today or timezone.now().date()).strftime("%Y%m%d")
    suffix = "".join(secrets.choice(_NUMBER_ALPHABET) for _ in range(6))
    return f"{day}-{suffix}"


def _replayed(customer_id: str, idempotency_key) -> Reservation | None:
    attempt = (
        BookingAttempt.objects.select_related("reservation")
        .filter(customer_id=customer_id, idempotency_key=idempotency_key)
        .first()
    )
    return attempt.reservation if attempt else None


def _check_active_cap(customer_id: str, now: dt.datetime) -> None:
    from ..conf import reservations_settings

    cap = int(reservations_settings.MAX_ACTIVE_PER_CUSTOMER)
    active = Reservation.objects.filter(
        customer_id=customer_id, status__in=HOLDING_STATUSES, end__gt=now
    ).count()
    if active >= cap:
        raise ReservationsError(429, ERR_429_TOO_MANY_ACTIVE_RESERVATIONS, {"max": cap})


def _offered_slot(schedule: slots.EffectiveSchedule | None, start: dt.datetime,
                  now: dt.datetime) -> slots.Slot:
    """The grid slot at *start*, or the refusal that explains its absence."""
    if schedule is None:
        raise ReservationsError(409, ERR_409_SLOT_NOT_OFFERED)
    slot = slots.slot_at(schedule, start)
    if slot is None:
        if slots.slot_at(schedule, start, with_exceptions=False) is not None:
            raise ReservationsError(409, ERR_409_SLOT_NOT_OFFERED)  # an exception closed it
        raise ReservationsError(400, ERR_400_START_NOT_ON_GRID)
    lead_from, horizon_end = slots.offered_window(schedule, now)
    if not lead_from <= slot.start < horizon_end:
        raise ReservationsError(409, ERR_409_SLOT_NOT_OFFERED)
    return slot


def _amount_base(amount, currency: str):
    from ..conf import reservations_settings

    base = reservations_settings.BASE_CURRENCY
    if amount is None:
        return None, ""
    try:
        value = reservations_settings.AMOUNT_BASE_CONVERTER(amount, currency, base)
    except Exception:
        logger.warning("reservations: AMOUNT_BASE_CONVERTER failed; amount_base stays NULL",
                       exc_info=True)
        return None, base
    if value is None or abs(value) >= money.AMOUNT_LIMIT:
        return None, base
    return value.quantize(money.QUANTUM), base


def _create(fields: dict) -> Reservation:
    for _ in range(_NUMBER_ATTEMPTS):
        try:
            with transaction.atomic():
                return Reservation.objects.create(number=new_number(), **fields)
        except IntegrityError:
            continue
    raise RuntimeError("could not mint a unique reservation number")  # pragma: no cover


def book(user, *, idempotency_key, bookable_type: str, bookable_key: str,
         start: dt.datetime, contact: Contact, comment: str = "",
         now: dt.datetime | None = None) -> tuple[Reservation, bool]:
    """Book the slot at *start*. Returns ``(reservation, created)``."""
    from ..conf import reservations_settings

    refusal = requires_account_refusal(user)
    if refusal is not None:
        raise refusal
    customer_id = str(user.pk)
    replay = _replayed(customer_id, idempotency_key)
    if replay is not None:
        return replay, False

    now = now or timezone.now()
    schedule_service.require_type(bookable_type)
    item = schedule_service.resolve_bookable(bookable_type, bookable_key)
    if not item.available:
        raise ReservationsError(409, ERR_409_BOOKABLE_UNAVAILABLE)
    start = start.astimezone(slots.UTC)
    if start <= now:
        raise ReservationsError(400, ERR_400_START_IN_PAST)
    _check_active_cap(customer_id, now)

    with mutate_and_emit() as emit:
        row = schedule_service.locked(bookable_type, bookable_key)
        replay = _replayed(customer_id, idempotency_key)
        if replay is not None:
            return replay, False
        schedule = schedule_service.from_row(row)
        slot = _offered_slot(schedule, start, now)
        taken = occupancy(bookable_type, bookable_key, slot.start, slot.end,
                          longest=dt.timedelta(days=1))
        if taken.holders(slot.start, slot.end) >= schedule.capacity:
            raise ReservationsError(409, ERR_409_SLOT_FULL)
        amount_base, base = _amount_base(item.price, item.currency)
        status = (ReservationStatus.CONFIRMED if reservations_settings.AUTO_CONFIRM
                  else ReservationStatus.PENDING)
        reservation = _create(dict(
            customer_id=customer_id,
            seller_id=item.seller_id,
            schedule=row,
            bookable_type=bookable_type,
            bookable_key=str(bookable_key),
            title=item.title,
            image=item.image,
            start=slot.start,
            end=slot.end,
            timezone=schedule.timezone,
            status=status,
            amount=item.price,
            currency=item.currency if item.price is not None else "",
            amount_base=amount_base,
            base_currency=base,
            contact_name=contact.name,
            contact_phone=contact.phone,
            contact_email=contact.email or "",
            comment=comment or "",
        ))
        BookingAttempt.objects.create(
            customer_id=customer_id, idempotency_key=idempotency_key, reservation=reservation
        )
        emit(events.EVENT_BOOKED, events.booked_payload(reservation), key=str(reservation.pk))
        if reservation.amount is not None:
            from ..payment import active_provider

            paid_status = active_provider().start(reservation, emit)
            if paid_status and paid_status != PaymentStatus.UNPAID:
                Reservation.objects.filter(pk=reservation.pk).update(payment_status=paid_status)
        events.notify_after_commit(events.NOTIFY_BOOKED, reservation.customer_id, reservation)
        events.notify_after_commit(events.NOTIFY_NEW_FOR_PROVIDER, reservation.seller_id, reservation)
        events.changed_after_commit(reservation.customer_id, reservation.seller_id)
    reservation.refresh_from_db()
    return reservation, True
