"""v1 URL set for stapel-reservations (plain paths, no router)."""
from typing import NamedTuple

from django.urls import path

from .views import (
    AgendaView,
    ProviderTransitionView,
    ReservationCancelView,
    ReservationDetailView,
    ReservationListView,
    ScheduleView,
    SlotsView,
)

BOOKABLE = "bookables/<str:bookable_type>/<str:bookable_key>/"

urlpatterns = [
    path(f"{BOOKABLE}slots/", SlotsView.as_view(), name="reservations-slots"),
    path(f"{BOOKABLE}schedule/", ScheduleView.as_view(), name="reservations-schedule"),
    path("reservations/", ReservationListView.as_view(), name="reservations-list"),
    path("reservations/<int:reservation_id>/", ReservationDetailView.as_view(), name="reservations-detail"),
    path(
        "reservations/<int:reservation_id>/cancel/",
        ReservationCancelView.as_view(),
        name="reservations-cancel",
    ),
    path("provider/agenda/", AgendaView.as_view(), name="reservations-agenda"),
    path(
        "provider/reservations/<int:reservation_id>/transition/",
        ProviderTransitionView.as_view(),
        name="reservations-provider-transition",
    ),
]


class GateEntry(NamedTuple):
    """One gated URL block: which flags gate which url patterns."""

    name: str
    flags: tuple
    patterns: tuple


#: No axis unmounts an endpoint (BOOKING_REQUIRES_ACCOUNT, AUTO_CONFIRM and
#: PAYMENT are behavioural), so the surface is one always-on block.
GATE_REGISTRY: dict = {
    "reservations.api": GateEntry("reservations.api", (), tuple(urlpatterns)),
}
