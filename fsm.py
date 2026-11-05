"""The reservation lifecycle as a table — the only place an edge is legal.

``TRANSITIONS[(from, to)]`` is the set of actors that may take the edge.
Anything not in the table is ``error.409.reservation_transition_invalid``.
Two edges carry a time guard on top of the table:

- the customer's cancel needs ``start - now >= cancel_before_minutes``
  (otherwise ``error.409.cancellation_window_closed``, checked by the
  service, since it is a different refusal);
- ``no_show`` needs ``now >= start``.

``payment_status`` is a second, independent axis (``PAYMENT_TRANSITIONS``),
moved only by the payment consumer.
"""
from __future__ import annotations

from .models import PaymentStatus as P
from .models import ReservationStatus as S

CUSTOMER = "customer"
PROVIDER = "provider"
STAFF = "staff"
SYSTEM = "system"
ACTORS = (CUSTOMER, PROVIDER, STAFF, SYSTEM)

#: What the provider endpoint may ask for.
PROVIDER_TARGETS = (S.CONFIRMED, S.CANCELLED_BY_PROVIDER, S.NO_SHOW)

TRANSITIONS: dict[tuple[str, str], frozenset[str]] = {
    (S.PENDING, S.CONFIRMED): frozenset({PROVIDER, STAFF}),
    (S.PENDING, S.CANCELLED_BY_CUSTOMER): frozenset({CUSTOMER}),
    (S.CONFIRMED, S.CANCELLED_BY_CUSTOMER): frozenset({CUSTOMER}),
    (S.PENDING, S.CANCELLED_BY_PROVIDER): frozenset({PROVIDER, STAFF}),
    (S.CONFIRMED, S.CANCELLED_BY_PROVIDER): frozenset({PROVIDER, STAFF}),
    (S.CONFIRMED, S.NO_SHOW): frozenset({PROVIDER, STAFF}),
    (S.CONFIRMED, S.COMPLETED): frozenset({SYSTEM}),
    (S.NEEDS_REVIEW, S.CONFIRMED): frozenset({STAFF}),
    (S.NEEDS_REVIEW, S.CANCELLED_BY_PROVIDER): frozenset({STAFF}),
}
# Any status may be flagged for review by the system (a payment mismatch).
for _status in S.values:
    if _status != S.NEEDS_REVIEW:
        TRANSITIONS[(_status, S.NEEDS_REVIEW)] = frozenset({SYSTEM})

PAYMENT_TRANSITIONS: dict[tuple[str, str], frozenset[str]] = {
    (P.UNPAID, P.PENDING): frozenset({SYSTEM}),
    (P.UNPAID, P.PAID): frozenset({SYSTEM}),
    (P.PENDING, P.PAID): frozenset({SYSTEM}),
    (P.PENDING, P.UNPAID): frozenset({SYSTEM}),
    (P.PAID, P.REFUNDED): frozenset({SYSTEM}),
}


class TransitionInvalid(Exception):
    def __init__(self, from_status: str, to_status: str):
        self.from_status = from_status
        self.to_status = to_status
        super().__init__(f"{from_status} -> {to_status}")


def allowed(from_status: str, to_status: str, actor: str, *, started: bool = True) -> bool:
    """Is the edge legal for *actor*? ``started`` = the slot has begun."""
    actors = TRANSITIONS.get((from_status, to_status))
    if not actors or actor not in actors:
        return False
    if to_status == S.NO_SHOW and not started:
        return False
    return True


def check(from_status: str, to_status: str, actor: str, *, started: bool = True) -> None:
    if not allowed(from_status, to_status, actor, started=started):
        raise TransitionInvalid(from_status, to_status)
