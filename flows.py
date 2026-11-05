"""Business flows of stapel-reservations (stapel_core.flows).

The Flow objects live here; HTTP steps are attached in ``views.py`` with
``@flow_step``. Literals are the canonical English source texts; i18n keys
are derived (``flow.<id>.title`` / ``.step.<order>.note``).
"""
from stapel_core.flows import Flow

BOOK = Flow(
    "reservations.book",
    title="Book a time slot",
    description=(
        "A visitor opens a bookable (a service listing, a room), sees the free "
        "slots computed from its schedule, and books one. The slot is re-counted "
        "under a lock on the bookable's schedule, so two customers racing for "
        "the last seat end as one reservation and one 'slot full'."
    ),
    actors=["Customer with an account (guests when BOOKING_REQUIRES_ACCOUNT is off)"],
)
BOOK.human(order=0, note="The customer presses 'Book' on a bookable's page")
BOOK.action("reservations.reservation.booked", order=4, note="The reservation is announced to the provider side")
BOOK.action("payment.completed", order=5, note="A payment fact marks a priced reservation paid")

MINE = Flow(
    "reservations.mine",
    title="Follow my reservations",
    description=(
        "The customer pages through their reservations, opens one, and cancels "
        "it while the cancellation window is open."
    ),
    actors=["Customer"],
)

PROVIDER = Flow(
    "reservations.provider",
    title="Run a bookable's agenda",
    description=(
        "The provider (the bookable's owner) sets opening hours, capacity and "
        "exceptions, works through the agenda, and confirms, cancels or marks "
        "a no-show."
    ),
    actors=["Provider", "Staff"],
)
PROVIDER.action(
    "reservations.reservation.status_changed", order=4, note="Every status move is announced"
)
