"""comm Functions provided by stapel-reservations (schemas in ``schemas/functions/``).

- ``reservations.reservation.status`` — a reservation's state for another service.
- ``reservations.upcoming_count`` — a user's holding reservations per role.
- ``reservations.export`` — cursor snapshot (``source_of_truth`` shape).

The bookable resolvers are NOT provided here: each type's owner provides
its own (``listings.purchasables``, ``<app>.bookables``) against the
contract in ``schemas/functions/bookables.json``.
"""
from stapel_core.comm import function

EXPORT_DEFAULT_LIMIT = 100
EXPORT_MAX_LIMIT = 500


@function("reservations.reservation.status")
def reservation_status(payload):
    from .models import Reservation
    from .money import to_wire

    reservation_id = str(payload["reservation_id"])
    reservation = (
        Reservation.objects.filter(pk=int(reservation_id)).first()
        if reservation_id.isdigit() else None
    )
    if reservation is None:
        raise LookupError(f"reservation {reservation_id} not found")
    return {
        "status": reservation.status,
        "payment_status": reservation.payment_status,
        "customer_id": reservation.customer_id,
        "seller_id": reservation.seller_id or None,
        "start": reservation.start.isoformat(),
        "end": reservation.end.isoformat(),
        "amount": to_wire(reservation.amount),
        "currency": reservation.currency or None,
    }


@function("reservations.upcoming_count")
def upcoming_count(payload):
    from .services.reservations import upcoming_count as count

    return count(str(payload["user_id"]))


@function("reservations.export")
def reservations_export(payload):
    from .models import Reservation
    from .money import to_wire

    limit = max(1, min(int(payload.get("limit") or EXPORT_DEFAULT_LIMIT), EXPORT_MAX_LIMIT))
    cursor = payload.get("cursor")
    qs = Reservation.objects.order_by("id")
    if cursor and str(cursor).isdigit():
        qs = qs.filter(id__gt=int(cursor))
    page = list(qs[: limit + 1])
    more = len(page) > limit
    page = page[:limit]
    rows = [
        {
            "reservation_id": str(r.pk),
            "number": r.number,
            "customer_id": r.customer_id,
            "seller_id": r.seller_id or None,
            "bookable_type": r.bookable_type,
            "bookable_key": r.bookable_key,
            "start": r.start.isoformat(),
            "end": r.end.isoformat(),
            "status": r.status,
            "payment_status": r.payment_status,
            "amount": to_wire(r.amount),
            "currency": r.currency or None,
            "booked_at": r.created_at.isoformat(),
            "seq": r.pk,
        }
        for r in page
    ]
    return {
        "rows": rows,
        "cursor": str(page[-1].pk) if more and page else None,
        "total": Reservation.objects.count(),
    }
