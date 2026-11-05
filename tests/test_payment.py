"""payment.completed: paid on a match, needs_review on a mismatch, idempotent."""
import pytest
from stapel_core.comm import emit, mutate_and_emit

from stapel_reservations.models import Reservation

from .factories import make_reservation
from .timing import at, book, weekday_ahead

pytestmark = pytest.mark.django_db


def paid(r, amount=None, currency=None, reference_type="reservation", ref="pay-1"):
    with mutate_and_emit():
        emit("payment.completed", {
            "reference_type": reference_type,
            "reference_key": str(r.pk),
            "amount": amount or str(r.amount),
            "currency": currency or r.currency or "USD",
            "provider_ref": ref,
        })
    r.refresh_from_db()
    return r


def test_matching_payment_marks_paid(user, captured_events):
    r = paid(make_reservation(user, amount="19.99"))
    assert r.payment_status == "paid" and r.provider_ref == "pay-1"
    assert [e.payload for e in captured_events if e.event_type == "reservations.reservation.paid"] == [
        {"reservation_id": str(r.pk), "provider_ref": "pay-1"}]


def test_short_payment_moves_to_needs_review(user, captured_events):
    r = paid(make_reservation(user, amount="19.99"), amount="10.00")
    assert r.status == "needs_review" and r.payment_status == "unpaid"
    changed = [e.payload for e in captured_events
               if e.event_type == "reservations.reservation.status_changed"]
    assert changed[0]["actor"] == "system" and changed[0]["reason"] == "payment_mismatch"


def test_wrong_currency_moves_to_needs_review(user):
    r = paid(make_reservation(user, amount="5.00"), currency="EUR")
    assert r.status == "needs_review" and r.payment_status == "unpaid"


def test_redelivery_is_a_no_op(user, captured_events):
    r = make_reservation(user)
    paid(r)
    paid(r)
    assert len([e for e in captured_events if e.event_type == "reservations.reservation.paid"]) == 1


def test_free_reservation_never_moves(user):
    r = paid(make_reservation(user, amount=None), amount="1.00", currency="USD")
    assert r.payment_status == "unpaid" and r.status == "confirmed"


def test_other_reference_types_are_ignored(user):
    assert paid(make_reservation(user), reference_type="order").payment_status == "unpaid"


def test_mock_provider_pays_through_the_consumer(auth_client, bookables, settings):
    settings.STAPEL_RESERVATIONS = {**settings.STAPEL_RESERVATIONS, "PAYMENT": "mock"}
    bookables.put("r1", price="30.00")
    body = book(auth_client, "r1", at(weekday_ahead(), 10)).json()
    assert Reservation.objects.get(pk=body["id"]).payment_status == "paid"


def test_none_provider_leaves_unpaid(auth_client, bookables):
    bookables.put("r1", price="30.00")
    body = book(auth_client, "r1", at(weekday_ahead(), 10)).json()
    assert body["payment_status"] == "unpaid"
