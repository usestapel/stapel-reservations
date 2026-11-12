"""Reservation services: reads, the lifecycle FSM, the payment fact, housekeeping.

Customer reads are scoped by ``customer_id``: a foreign id and an absent id
answer the same 404, with no staff bypass. Provider actions are scoped by
``seller_id`` with a staff bypass. Every status move goes through
:func:`transition`, which checks the table in ``fsm.py`` and emits
``reservations.reservation.status_changed`` in the same transaction.
"""
from __future__ import annotations

import datetime as dt
import logging
from decimal import Decimal, InvalidOperation

from django.db.models import QuerySet
from django.utils import timezone
from stapel_core.comm import mutate_and_emit

from .. import fsm
from ..errors import (
    ERR_404_RESERVATION_NOT_FOUND,
    ERR_409_CANCELLATION_WINDOW_CLOSED,
    ERR_409_RESERVATION_TRANSITION_INVALID,
)
from ..models import (
    HOLDING_STATUSES,
    BookingAttempt,
    PaymentStatus,
    Reservation,
    ReservationStatus,
    Schedule,
)
from . import ReservationsError, events
from .schedules import is_staff, require_account

logger = logging.getLogger(__name__)

#: A confirmed reservation is completed this long after its end.
COMPLETE_AFTER = dt.timedelta(hours=1)
#: Upper bound of rows one housekeeping pass touches.
BATCH = 500


def _statuses(statuses) -> list[str]:
    return [s for s in (statuses or []) if s in ReservationStatus.values]


def for_customer(customer_id: str, statuses=None) -> QuerySet:
    qs = Reservation.objects.filter(customer_id=str(customer_id))
    wanted = _statuses(statuses)
    if wanted:
        qs = qs.filter(status__in=wanted)
    return qs


def agenda(seller_id: str, start=None, end=None, statuses=None) -> QuerySet:
    qs = Reservation.objects.filter(seller_id=str(seller_id))
    if start is not None:
        qs = qs.filter(end__gt=start)
    if end is not None:
        qs = qs.filter(start__lt=end)
    wanted = _statuses(statuses)
    if wanted:
        qs = qs.filter(status__in=wanted)
    return qs


def get_owned(customer_id: str, reservation_id) -> Reservation:
    reservation = for_customer(customer_id).filter(pk=reservation_id).first()
    if reservation is None:
        raise ReservationsError(404, ERR_404_RESERVATION_NOT_FOUND)
    return reservation


def get_for_provider(user, reservation_id) -> tuple[Reservation, str]:
    """The reservation and the actor the caller acts as; 404 for strangers."""
    require_account(user)
    reservation = Reservation.objects.filter(pk=reservation_id).first()
    if reservation is not None:
        if reservation.seller_id and reservation.seller_id == str(user.pk):
            return reservation, fsm.PROVIDER
        if is_staff(user):
            return reservation, fsm.STAFF
    raise ReservationsError(404, ERR_404_RESERVATION_NOT_FOUND)


def _invalid(reservation: Reservation, to_status: str) -> ReservationsError:
    return ReservationsError(
        409, ERR_409_RESERVATION_TRANSITION_INVALID,
        {"from": reservation.status, "to": to_status},
    )


def cancel_window_open(reservation: Reservation, now: dt.datetime | None = None) -> bool:
    """May the customer still cancel? ``start - now >= cancel_before_minutes``."""
    now = now or timezone.now()
    minutes = _cancel_before_minutes(reservation)
    return reservation.start - now >= dt.timedelta(minutes=minutes)


def _cancel_before_minutes(reservation: Reservation) -> int:
    from .schedules import default_values

    schedule = reservation.schedule
    if schedule is not None and schedule.explicit:
        return int(schedule.cancel_before_minutes)
    return int(default_values()["cancel_before_minutes"])


def customer_may_cancel(reservation: Reservation, now: dt.datetime | None = None) -> bool:
    return (
        fsm.allowed(reservation.status, ReservationStatus.CANCELLED_BY_CUSTOMER, fsm.CUSTOMER)
        and cancel_window_open(reservation, now)
    )


def transition(reservation_id, to_status: str, *, actor: str, reason: str = "",
               emit=None, now: dt.datetime | None = None) -> Reservation:
    """Move a reservation along the FSM as *actor*; emits the status fact.

    Pass *emit* to join a caller's ``mutate_and_emit`` block.
    """
    if emit is None:
        with mutate_and_emit() as scoped:
            return transition(reservation_id, to_status, actor=actor, reason=reason,
                              emit=scoped, now=now)
    now = now or timezone.now()
    reservation = Reservation.objects.select_for_update().get(pk=reservation_id)
    try:
        fsm.check(reservation.status, to_status, actor, started=now >= reservation.start)
    except fsm.TransitionInvalid:
        raise _invalid(reservation, to_status) from None
    from_status = reservation.status
    reservation.status = to_status
    fields = ["status", "updated_at"]
    if to_status == ReservationStatus.CANCELLED_BY_PROVIDER and reason:
        reservation.cancel_reason = reason[:200]
        fields.append("cancel_reason")
    reservation.save(update_fields=fields)
    emit(  # emit-check: ok — emit is always a caller's mutate_and_emit emitter (see top)
        events.EVENT_STATUS_CHANGED,
        events.status_changed_payload(reservation, from_status, actor, reason),
        key=str(reservation.pk),
    )
    events.notify_after_commit(
        events.NOTIFY_STATUS_CHANGED, reservation.customer_id, reservation,
        from_status=from_status, reason=reason,
    )
    events.changed_after_commit(reservation.customer_id, reservation.seller_id)
    return reservation


def cancel_owned(customer_id: str, reservation_id, now: dt.datetime | None = None) -> Reservation:
    """The customer cancels inside the window."""
    now = now or timezone.now()
    reservation = get_owned(customer_id, reservation_id)
    target = ReservationStatus.CANCELLED_BY_CUSTOMER
    if not fsm.allowed(reservation.status, target, fsm.CUSTOMER):
        raise _invalid(reservation, target)
    if not cancel_window_open(reservation, now):
        raise ReservationsError(409, ERR_409_CANCELLATION_WINDOW_CLOSED)
    transition(reservation.pk, target, actor=fsm.CUSTOMER, now=now)
    return get_owned(customer_id, reservation_id)


def provider_transition(user, reservation_id, to_status: str, reason: str = "",
                        now: dt.datetime | None = None) -> Reservation:
    reservation, actor = get_for_provider(user, reservation_id)
    if to_status not in fsm.PROVIDER_TARGETS:
        raise _invalid(reservation, to_status)
    return transition(reservation.pk, to_status, actor=actor, reason=reason, now=now)


def upcoming_count(user_id: str, now: dt.datetime | None = None) -> dict:
    """Holding reservations that have not ended, per role."""
    now = now or timezone.now()
    holding = Reservation.objects.filter(status__in=HOLDING_STATUSES, end__gt=now)
    return {
        "as_customer": holding.filter(customer_id=str(user_id)).count(),
        "as_provider": holding.filter(seller_id=str(user_id)).count(),
    }


def _amount(raw) -> Decimal | None:
    try:
        value = Decimal(str(raw))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return value if value.is_finite() else None


def apply_payment(payload: dict) -> str:
    """Apply one payment fact (``reservations.payment.completed`` or the
    payment module's ``payment.completed``). Returns what happened.

    Idempotent by state: a fact for an already-paid reservation with the same
    ``provider_ref`` is a no-op. An amount or currency that differs from the
    reservation's moves it to ``needs_review`` and leaves ``payment_status``
    alone — a short payment is not a paid reservation. A free reservation
    (``amount`` NULL) never moves.
    """
    if payload.get("reference_type") != "reservation":
        return "ignored"
    key = str(payload.get("reference_key") or "")
    if not key.isdigit():
        logger.warning("reservations: payment.completed for a non-reservation key %r", key)
        return "ignored"
    provider_ref = str(payload.get("provider_ref") or "")[:128]
    with mutate_and_emit() as emit:
        reservation = Reservation.objects.select_for_update().filter(pk=int(key)).first()
        if reservation is None:
            logger.warning("reservations: payment.completed for unknown reservation %s", key)
            return "unknown"
        if reservation.amount is None:
            logger.error("reservations: payment.completed for free reservation %s ignored", key)
            return "ignored"
        if (reservation.payment_status == PaymentStatus.PAID
                and reservation.provider_ref == provider_ref):
            return "duplicate"
        amount = _amount(payload.get("amount"))
        currency = str(payload.get("currency") or "")
        if amount is None or amount != reservation.amount or currency != reservation.currency:
            logger.error(
                "reservations: payment.completed for reservation %s does not match: paid %s %s, "
                "due %s %s; moved to needs_review",
                reservation.pk, payload.get("amount"), currency,
                reservation.amount, reservation.currency,
            )
            reservation.provider_ref = provider_ref
            reservation.save(update_fields=["provider_ref", "updated_at"])
            if reservation.status != ReservationStatus.NEEDS_REVIEW:
                transition(
                    reservation.pk, ReservationStatus.NEEDS_REVIEW,
                    actor=fsm.SYSTEM, reason="payment_mismatch", emit=emit,
                )
            return "mismatch"
        if (reservation.payment_status, PaymentStatus.PAID) not in fsm.PAYMENT_TRANSITIONS:
            logger.warning(
                "reservations: payment.completed for reservation %s in payment state %s ignored",
                reservation.pk, reservation.payment_status,
            )
            return "ignored"
        reservation.payment_status = PaymentStatus.PAID
        reservation.provider_ref = provider_ref
        reservation.save(update_fields=["payment_status", "provider_ref", "updated_at"])
        emit(
            events.EVENT_PAID,
            {"reservation_id": str(reservation.pk), "provider_ref": provider_ref},
            key=str(reservation.pk),
        )
    return "paid"


# ── housekeeping (beat) ───────────────────────────────────────────────────


def complete_past(now: dt.datetime | None = None) -> int:
    """Confirmed reservations that ended over an hour ago become completed."""
    now = now or timezone.now()
    ids = list(
        Reservation.objects.filter(
            status=ReservationStatus.CONFIRMED, end__lt=now - COMPLETE_AFTER
        ).order_by("id").values_list("id", flat=True)[:BATCH]
    )
    done = 0
    for reservation_id in ids:
        try:
            transition(reservation_id, ReservationStatus.COMPLETED, actor=fsm.SYSTEM, now=now)
            done += 1
        except ReservationsError:
            continue  # moved by someone else since the read
    return done


def send_reminders(now: dt.datetime | None = None) -> int:
    """One reminder per holding reservation, ``REMINDER_MINUTES_BEFORE`` ahead.

    The dedup key is ``reminder_sent_at``: it is claimed with a conditional
    UPDATE before the notification leaves, so two beat workers never both
    send one.
    """
    from ..conf import reservations_settings

    minutes = int(reservations_settings.REMINDER_MINUTES_BEFORE or 0)
    if minutes <= 0 or not reservations_settings.NOTIFY:
        return 0
    now = now or timezone.now()
    due = Reservation.objects.filter(
        status__in=HOLDING_STATUSES,
        reminder_sent_at__isnull=True,
        start__gt=now,
        start__lte=now + dt.timedelta(minutes=minutes),
    ).order_by("start", "id")[:BATCH]
    sent = 0
    for reservation in due:
        claimed = Reservation.objects.filter(
            pk=reservation.pk, reminder_sent_at__isnull=True
        ).update(reminder_sent_at=now)
        if not claimed:
            continue
        data = events.variables(reservation, dedup_key=f"{reservation.pk}:reminder")
        if events.notify(events.NOTIFY_REMINDER, reservation.customer_id, data):
            sent += 1
    return sent


def purge_attempts(days: int | None = None, now: dt.datetime | None = None) -> int:
    """Delete idempotency rows older than ``ATTEMPT_TTL_DAYS``."""
    from ..conf import reservations_settings

    days = int(days if days is not None else reservations_settings.ATTEMPT_TTL_DAYS)
    now = now or timezone.now()
    removed, _ = BookingAttempt.objects.filter(created_at__lt=now - dt.timedelta(days=days)).delete()
    return removed


def merge_users(from_user_id: str, into_user_id: str) -> dict:
    """Re-parent both roles and owned schedules. Idempotent."""
    customers = Reservation.objects.filter(customer_id=from_user_id).update(customer_id=into_user_id)
    sellers = Reservation.objects.filter(seller_id=from_user_id).update(seller_id=into_user_id)
    schedules = Schedule.objects.filter(owner_id=from_user_id).update(owner_id=into_user_id)
    survivor_keys = set(
        BookingAttempt.objects.filter(customer_id=into_user_id).values_list("idempotency_key", flat=True)
    )
    BookingAttempt.objects.filter(customer_id=from_user_id, idempotency_key__in=survivor_keys).delete()
    BookingAttempt.objects.filter(customer_id=from_user_id).update(customer_id=into_user_id)
    return {"as_customer": customers, "as_provider": sellers, "schedules": schedules}


__all__ = [
    "agenda", "apply_payment", "cancel_owned", "complete_past", "customer_may_cancel",
    "for_customer", "get_owned", "merge_users", "provider_transition", "purge_attempts",
    "send_reminders", "transition", "upcoming_count",
]

