"""Reservations written directly, for tests that start after booking."""
import datetime as dt
import itertools
from decimal import Decimal

from stapel_reservations.models import Reservation

_seq = itertools.count(1)


def make_reservation(customer, *, seller="seller-1", status="confirmed", start=None,
                     minutes=60, amount="25.00", currency="USD", key="r1", **extra):
    n = next(_seq)
    start = start or (dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=5)).replace(
        minute=0, second=0, microsecond=0)
    return Reservation.objects.create(
        number=f"20260101-T{n:05d}",
        customer_id=str(customer.pk) if hasattr(customer, "pk") else str(customer),
        seller_id=str(seller.pk) if hasattr(seller, "pk") else str(seller),
        bookable_type="room",
        bookable_key=key,
        title="Room r1",
        start=start,
        end=start + dt.timedelta(minutes=minutes),
        timezone="UTC",
        status=status,
        amount=None if amount is None else Decimal(amount),
        currency=currency if amount is not None else "",
        contact_name="Ann Customer",
        contact_phone="+1 555 0100",
        contact_email="ann@example.com",
        comment="window seat",
        **extra,
    )
