"""user.merged re-parents both roles and owned schedules, idempotently."""
import pytest
from stapel_core.comm import emit, mutate_and_emit

from stapel_reservations.models import BookingAttempt, Reservation, Schedule

from .factories import make_reservation

pytestmark = pytest.mark.django_db


def merged(frm, into):
    with mutate_and_emit():
        emit("user.merged", {"from_user_id": str(frm), "into_user_id": str(into)})


def test_both_roles_and_schedules_follow(user, other_user):
    as_customer = make_reservation(user, seller="p1")
    as_provider = make_reservation("c9", seller=user)
    Schedule.objects.create(bookable_type="room", bookable_key="r1", owner_id=str(user.pk))
    BookingAttempt.objects.create(customer_id=str(user.pk),
                                  idempotency_key="00000000-0000-0000-0000-000000000001",
                                  reservation=as_customer)
    merged(user.pk, other_user.pk)
    assert Reservation.objects.get(pk=as_customer.pk).customer_id == str(other_user.pk)
    assert Reservation.objects.get(pk=as_provider.pk).seller_id == str(other_user.pk)
    assert Schedule.objects.get().owner_id == str(other_user.pk)
    assert BookingAttempt.objects.get().customer_id == str(other_user.pk)
    merged(user.pk, other_user.pk)  # redelivery
    assert Reservation.objects.filter(customer_id=str(other_user.pk)).count() == 1


def test_colliding_idempotency_keys_keep_the_survivor(user, other_user):
    a = make_reservation(user)
    b = make_reservation(other_user)
    key = "00000000-0000-0000-0000-000000000002"
    BookingAttempt.objects.create(customer_id=str(user.pk), idempotency_key=key, reservation=a)
    BookingAttempt.objects.create(customer_id=str(other_user.pk), idempotency_key=key, reservation=b)
    merged(user.pk, other_user.pk)
    assert list(BookingAttempt.objects.values_list("reservation_id", flat=True)) == [b.pk]


def test_self_merge_is_a_no_op(user):
    r = make_reservation(user)
    merged(user.pk, user.pk)
    assert Reservation.objects.get(pk=r.pk).customer_id == str(user.pk)
