"""Erasure keeps the economics and pseudonymizes the person."""
from decimal import Decimal

import pytest
from stapel_core.gdpr import gdpr_registry, registered_gdpr_owners

from stapel_reservations.gdpr import ReservationsGDPRProvider, erase_subject
from stapel_reservations.models import BookingAttempt, Reservation, Schedule, ScheduleException

from .factories import make_reservation

pytestmark = pytest.mark.django_db


def test_owner_and_provider_are_registered():
    assert registered_gdpr_owners()["reservations"] == ("account",)
    assert any(p.section == "reservations" for p in gdpr_registry.providers)


def test_erase_keeps_amounts_and_pseudonymizes(user):
    r = make_reservation(user, amount="42.00")
    provided = make_reservation("c2", seller=user)
    row = Schedule.objects.create(bookable_type="room", bookable_key="r1", owner_id=str(user.pk))
    ScheduleException.objects.create(schedule=row, date="2026-12-24", windows=[])
    BookingAttempt.objects.create(customer_id=str(user.pk),
                                  idempotency_key="00000000-0000-0000-0000-000000000009", reservation=r)
    Reservation.objects.filter(pk=r.pk).update(schedule=row)
    counts = erase_subject("account", str(user.pk))
    assert counts == {"schedules": 1, "reservations": 1, "reservations_as_provider": 1,
                      "booking_attempts": 1}
    r.refresh_from_db()
    assert r.amount == Decimal("42.00") and r.status == "confirmed"
    assert r.customer_id.startswith("erased:") and r.customer_id != str(user.pk)
    assert (r.contact_name, r.contact_phone, r.contact_email, r.comment) == ("erased", "erased", "", "")
    assert r.schedule_id is None
    assert Reservation.objects.get(pk=provided.pk).seller_id == r.customer_id
    assert not Schedule.objects.exists() and not ScheduleException.objects.exists()


def test_erase_is_idempotent(user):
    make_reservation(user)
    erase_subject("account", str(user.pk))
    pseudonym = Reservation.objects.get().customer_id
    assert erase_subject("account", str(user.pk)) == {
        "schedules": 0, "reservations": 0, "reservations_as_provider": 0, "booking_attempts": 0}
    assert Reservation.objects.get().customer_id == pseudonym


def test_other_subject_types_are_not_claimed():
    assert erase_subject("workspace", "w1") is None


def test_export(user):
    make_reservation(user)
    make_reservation("c2", seller=user)
    Schedule.objects.create(bookable_type="room", bookable_key="r1", owner_id=str(user.pk))
    out = ReservationsGDPRProvider().export(str(user.pk))
    assert out["reservations_as_customer"][0]["contact"]["name"] == "Ann Customer"
    assert len(out["reservations_as_provider"]) == 1
    assert out["schedules"][0]["bookable_key"] == "r1"
