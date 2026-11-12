"""Facts and courtesies stapel-reservations sends: emits, notifications, signals.

Emits go through the caller's ``mutate_and_emit`` emitter (key =
reservation id), so the outbox row commits with the mutation. Contact fields
never ride the bus. Notifications and realtime signals are best-effort and
leave only after commit.
"""
from __future__ import annotations

import logging

from django.db import transaction

from ..money import to_wire

logger = logging.getLogger(__name__)

EVENT_BOOKED = "reservations.reservation.booked"
EVENT_STATUS_CHANGED = "reservations.reservation.status_changed"
EVENT_PAID = "reservations.reservation.paid"
#: A payment for a reservation completed — emitted by the PAYMENT providers
#: registered here. ``payment.completed`` (stapel-billing's) is only read.
EVENT_PAYMENT_COMPLETED = "reservations.payment.completed"
#: The payment module's fact reservations consumes and never emits.
EVENT_FOREIGN_PAYMENT_COMPLETED = "payment.completed"
SIGNAL_CHANGED = "reservations.changed"

NOTIFY_BOOKED = "reservations.booked"
NOTIFY_STATUS_CHANGED = "reservations.status_changed"
NOTIFY_REMINDER = "reservations.reminder"
NOTIFY_NEW_FOR_PROVIDER = "reservations.new_for_provider"


def booked_payload(reservation) -> dict:
    return {
        "reservation_id": str(reservation.pk),
        "customer_id": reservation.customer_id,
        "seller_id": reservation.seller_id or None,
        "bookable_type": reservation.bookable_type,
        "bookable_key": reservation.bookable_key,
        "start": reservation.start.isoformat(),
        "end": reservation.end.isoformat(),
        "amount": to_wire(reservation.amount),
        "currency": reservation.currency or None,
        "status": reservation.status,
    }


def fact_user_id(user_id) -> str | None:
    """``user_id`` on a payment fact: null when it names a guest account.

    A guest id addresses nobody (no receipt, no account page), so a fact that
    may reach a payer carries null for it. An id that no longer resolves
    (erased, another service's user table) is passed through as stored.
    """
    if not user_id:
        return None
    from django.contrib.auth import get_user_model
    from django.core.exceptions import ValidationError

    try:
        user = get_user_model().objects.filter(pk=user_id).first()
    except (ValueError, TypeError, ValidationError):
        return str(user_id)
    if user is not None and getattr(user, "is_anonymous", False):
        return None
    return str(user_id)


def status_changed_payload(reservation, from_status: str, actor: str, reason: str = "") -> dict:
    payload = {
        "reservation_id": str(reservation.pk),
        "customer_id": reservation.customer_id,
        "seller_id": reservation.seller_id or None,
        "from": from_status,
        "to": reservation.status,
        "actor": actor,
    }
    if reason:
        payload["reason"] = reason
    return payload


def reservation_url(reservation) -> str:
    from ..conf import reservations_settings

    template = reservations_settings.RESERVATION_URL_TEMPLATE or ""
    if not template:
        return ""
    try:
        return template.format(reservation_id=reservation.pk, number=reservation.number)
    except (KeyError, IndexError, ValueError):
        logger.warning("RESERVATION_URL_TEMPLATE %r cannot be formatted", template)
        return ""


def local_start(reservation) -> str:
    """The start as the customer reads it: wall clock in the schedule's zone."""
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    try:
        tz = ZoneInfo(reservation.timezone or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        tz = ZoneInfo("UTC")
    return reservation.start.astimezone(tz).strftime("%Y-%m-%d %H:%M")


def variables(reservation, **extra) -> dict:
    return {
        "reservation_id": str(reservation.pk),
        "reservation_number": reservation.number,
        "title": reservation.title,
        "start": reservation.start.isoformat(),
        "start_local": local_start(reservation),
        "timezone": reservation.timezone,
        "status": reservation.status,
        "amount": to_wire(reservation.amount) or "",
        "currency": reservation.currency,
        "reservation_url": reservation_url(reservation),
        **extra,
    }


def notify(notification_type: str, user_id: str, data: dict) -> bool:
    """Send one notification now (best-effort). Returns whether it was queued."""
    from ..conf import reservations_settings

    if not reservations_settings.NOTIFY or not user_id:
        return False
    try:
        from stapel_core.notifications.publish import request_notification

        return bool(request_notification(
            notification_type,
            user_id=user_id,
            variables=data,
            source_service="reservations",
        ))
    except Exception:
        logger.warning(
            "reservations: %s notification for reservation %s not sent",
            notification_type, data.get("reservation_id"), exc_info=True,
        )
        return False


def notify_after_commit(notification_type: str, user_id: str, reservation, **extra) -> None:
    """Best-effort notification, sent once the transaction commits."""
    from ..conf import reservations_settings

    if not reservations_settings.NOTIFY or not user_id:
        return
    data = variables(reservation, **extra)
    transaction.on_commit(lambda: notify(notification_type, user_id, data))


def changed_after_commit(*user_ids: str) -> None:
    """Realtime hint for badges (a no-op without a signal transport)."""
    targets = [u for u in dict.fromkeys(user_ids) if u]
    if targets:
        transaction.on_commit(lambda: [_signal(u) for u in targets])


def _signal(user_id: str) -> None:
    from stapel_core.comm import SignalError, signal, stream_key

    from .reservations import upcoming_count

    counts = upcoming_count(user_id)
    try:
        signal(
            stream_key("reservations", "user", user_id),
            SIGNAL_CHANGED,
            {"upcoming_count": counts["as_customer"], "as_provider": counts["as_provider"]},
        )
    except SignalError:
        logger.warning("reservations: signal for user %s not addressable", user_id)
