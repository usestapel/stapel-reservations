"""GDPR for stapel-reservations — the ledger rule: the person goes, the economics stay.

Erasure of an ``account``:

- the user's schedules (as provider) are deleted with their exceptions;
  reservations that came from them keep their snapshot (``schedule`` NULL);
- reservations the user booked keep amounts, statuses and times, while the
  id and text that name the person are replaced: ``customer_id`` by the fleet
  pseudonym (``stapel_core.gdpr.pseudonymize``), the contact snapshot and the
  comment by blanks;
- reservations the user provided keep everything but ``seller_id``, which
  becomes the same pseudonym;
- idempotency rows are deleted (they name the user and carry no economics).

One operation, :func:`erase_subject`, reached by the in-process provider and
by ``register_gdpr_owner``'s ``gdpr.erasure.requested`` / ``user.deleted``
subscribers alike.
"""
from __future__ import annotations

from stapel_core.gdpr import GDPRProvider

#: Marker written over erased snapshot text.
ERASED = "erased"


def _reservation_row(r) -> dict:
    return {
        "number": r.number,
        "bookable_type": r.bookable_type,
        "bookable_key": r.bookable_key,
        "title": r.title,
        "start": r.start.isoformat(),
        "end": r.end.isoformat(),
        "status": r.status,
        "payment_status": r.payment_status,
        "amount": None if r.amount is None else str(r.amount),
        "currency": r.currency,
        "contact": {"name": r.contact_name, "phone": r.contact_phone, "email": r.contact_email},
        "comment": r.comment,
        "created_at": r.created_at.isoformat(),
    }


class ReservationsGDPRProvider(GDPRProvider):
    section = "reservations"

    def export(self, user_id) -> dict:
        from .models import Reservation, Schedule

        user_id = str(user_id)
        schedules = [
            {
                "bookable_type": s.bookable_type,
                "bookable_key": s.bookable_key,
                "timezone": s.timezone,
                "rules": s.rules,
                "exceptions": [
                    {"date": e.date.isoformat(), "windows": e.windows} for e in s.exceptions.all()
                ],
            }
            for s in Schedule.objects.filter(owner_id=user_id, explicit=True).prefetch_related("exceptions")
        ]
        return {
            "schedules": schedules,
            "reservations_as_customer": [
                _reservation_row(r) for r in Reservation.objects.filter(customer_id=user_id)
            ],
            "reservations_as_provider": [
                _reservation_row(r) for r in Reservation.objects.filter(seller_id=user_id)
            ],
        }

    def delete(self, user_id) -> None:
        erase_subject("account", user_id)

    #: After erasure the rows hold amounts and a pseudonym: that IS the
    #: anonymisation, so one operation answers both names.
    anonymize = delete


OWNER = ReservationsGDPRProvider.section
SUBJECT_TYPES = ("account",)


def erase_subject(subject_type, subject_key, workspace_id=None):
    """Erase one account's personal data. Idempotent; counts what it touched."""
    from django.db import transaction
    from stapel_core.gdpr.owners import pseudonymize

    from .models import BookingAttempt, Reservation, Schedule

    if subject_type != "account" or not subject_key:
        return None
    user_id = str(subject_key)
    with transaction.atomic():
        schedules = Schedule.objects.filter(owner_id=user_id)
        schedule_count = schedules.count()
        schedules.delete()
        attempts, _ = BookingAttempt.objects.filter(customer_id=user_id).delete()
        reservations = Reservation.objects.filter(customer_id=user_id).update(
            customer_id=pseudonymize(user_id),
            contact_name=ERASED,
            contact_phone=ERASED,
            contact_email="",
            comment="",
        )
        provided = Reservation.objects.filter(seller_id=user_id).update(seller_id=pseudonymize(user_id))
    return {
        "schedules": schedule_count,
        "reservations": reservations,
        "reservations_as_provider": provided,
        "booking_attempts": attempts,
    }
