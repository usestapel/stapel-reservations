"""The transition table, every (status, target, actor) cell, with its inversion."""
import datetime as dt
import itertools

import pytest

from stapel_reservations import fsm
from stapel_reservations.models import Reservation, ReservationStatus
from stapel_reservations.services import ReservationsError
from stapel_reservations.services.reservations import transition

from .factories import make_reservation

STATUSES = list(ReservationStatus.values)
S = ReservationStatus


def test_table_is_the_spec():
    expected = {
        (S.PENDING, S.CONFIRMED): {fsm.PROVIDER, fsm.STAFF},
        (S.PENDING, S.CANCELLED_BY_CUSTOMER): {fsm.CUSTOMER},
        (S.CONFIRMED, S.CANCELLED_BY_CUSTOMER): {fsm.CUSTOMER},
        (S.PENDING, S.CANCELLED_BY_PROVIDER): {fsm.PROVIDER, fsm.STAFF},
        (S.CONFIRMED, S.CANCELLED_BY_PROVIDER): {fsm.PROVIDER, fsm.STAFF},
        (S.CONFIRMED, S.NO_SHOW): {fsm.PROVIDER, fsm.STAFF},
        (S.CONFIRMED, S.COMPLETED): {fsm.SYSTEM},
        (S.NEEDS_REVIEW, S.CONFIRMED): {fsm.STAFF},
        (S.NEEDS_REVIEW, S.CANCELLED_BY_PROVIDER): {fsm.STAFF},
    }
    expected.update({(s, S.NEEDS_REVIEW): {fsm.SYSTEM} for s in STATUSES if s != S.NEEDS_REVIEW})
    assert {k: set(v) for k, v in fsm.TRANSITIONS.items()} == expected


def test_no_show_needs_the_start_to_have_passed():
    assert not fsm.allowed(S.CONFIRMED, S.NO_SHOW, fsm.PROVIDER, started=False)
    assert fsm.allowed(S.CONFIRMED, S.NO_SHOW, fsm.PROVIDER, started=True)


CELLS = list(itertools.product(STATUSES, STATUSES, fsm.ACTORS))


@pytest.mark.django_db
@pytest.mark.parametrize("frm,to,actor", CELLS, ids=[f"{f}->{t}:{a}" for f, t, a in CELLS])
def test_every_cell(frm, to, actor, user):
    """Each cell moves exactly when the table says so (slot already started)."""
    start = dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=10)
    r = make_reservation(user, status=frm, start=start)
    legal = actor in fsm.TRANSITIONS.get((frm, to), frozenset())
    if legal:
        transition(r.pk, to, actor=actor)
        assert Reservation.objects.get(pk=r.pk).status == to
    else:
        with pytest.raises(ReservationsError) as exc:
            transition(r.pk, to, actor=actor)
        assert exc.value.status == 409
        assert exc.value.key == "error.409.reservation_transition_invalid"
        assert Reservation.objects.get(pk=r.pk).status == frm


@pytest.mark.django_db
@pytest.mark.parametrize("frm", STATUSES)
@pytest.mark.parametrize("to", list(fsm.PROVIDER_TARGETS))
def test_provider_endpoint_follows_the_table(frm, to, client_for, provider, user):
    start = dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=10)
    r = make_reservation(user, seller=provider, status=frm, start=start)
    resp = client_for(provider).post(
        f"/reservations/api/v1/provider/reservations/{r.pk}/transition/", {"to": to}, format="json")
    expected = 200 if fsm.PROVIDER in fsm.TRANSITIONS.get((frm, to), frozenset()) else 409
    assert resp.status_code == expected, (frm, to, resp.content)


@pytest.mark.django_db
@pytest.mark.parametrize("frm", STATUSES)
def test_customer_cancel_follows_the_table(frm, client_for, user):
    r = make_reservation(user, status=frm)  # five days ahead: window open
    resp = client_for(user).post(f"/reservations/api/v1/reservations/{r.pk}/cancel/")
    expected = 200 if frm in (S.PENDING, S.CONFIRMED) else 409
    assert resp.status_code == expected, (frm, resp.content)
