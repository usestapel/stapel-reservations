"""The double-booking proof: the slot is re-counted under the schedule-row lock.

SQLite has no row locks (Django drops FOR UPDATE there), so two OS threads
cannot prove the lock on this harness. What is proved here:

1. the lock is taken — ``select_for_update()`` on ``Schedule`` — BEFORE the
   holders of the slot are counted (ordering spy);
2. two interleaved writers, one slot, capacity 1: the rival's reservation
   commits after our resolver call and before our lock; we count after the
   lock, so the end is one 201 and one 409 ``slot_full``;
3. inversion: with the count moved before the lock (the classic defect),
   the same interleaving double-books — the test can see the defect.
On Postgres the lock makes step 2 the only possible interleaving.
"""
import pytest
from django.contrib.auth import get_user_model

from stapel_reservations.models import Reservation, Schedule
from stapel_reservations.services import booking as booking_service
from stapel_reservations.services import schedules as schedule_service

from .timing import at, book, weekday_ahead


def _users():
    model = get_user_model()
    return model.objects.create_user(username="w1", password="x"), model.objects.create_user(
        username="w2", password="x")


@pytest.mark.django_db(transaction=True)
class TestDoubleBooking:
    def test_lock_is_taken_before_the_count(self, bookables, monkeypatch):
        bookables.put("r1")
        u1, _ = _users()
        order = []
        from django.db.models import QuerySet

        real_sfu = QuerySet.select_for_update

        def sfu_spy(self, *a, **kw):
            order.append(f"lock:{self.model.__name__}")
            return real_sfu(self, *a, **kw)

        real_occ = booking_service.occupancy

        def occ_spy(*a, **kw):
            order.append("count")
            return real_occ(*a, **kw)

        monkeypatch.setattr(QuerySet, "select_for_update", sfu_spy)
        monkeypatch.setattr(booking_service, "occupancy", occ_spy)
        booking_service.book(
            u1, idempotency_key="00000000-0000-0000-0000-000000000001",
            bookable_type="room", bookable_key="r1", start=at(weekday_ahead(), 10),
            contact=booking_service.Contact(name="A", phone="1"),
        )
        assert "lock:Schedule" in order and "count" in order
        assert order.index("lock:Schedule") < order.index("count")

    def _interleave(self, monkeypatch, client_for, start):
        """Writer 2 commits its booking after writer 1 resolved, before it locks.

        The hook is the last step before writer 1 opens its transaction, so
        the rival's commit is real (not nested in writer 1's transaction).
        """
        u1, u2 = _users()
        real_cap = booking_service._check_active_cap
        state = {"raced": False}

        def rival_first(customer_id, now):
            real_cap(customer_id, now)
            if not state["raced"]:
                state["raced"] = True
                state["rival"] = book(client_for(u2), "r1", start)

        monkeypatch.setattr(booking_service, "_check_active_cap", rival_first)
        mine = book(client_for(u1), "r1", start)
        return mine, state["rival"]

    def test_two_writers_one_seat_one_201_one_409(self, bookables, client_for, monkeypatch):
        bookables.put("r1")
        start = at(weekday_ahead(), 10)
        mine, rival = self._interleave(monkeypatch, client_for, start)
        assert (rival.status_code, mine.status_code) == (201, 409)
        assert mine.json()["localizable_error"] == "error.409.slot_full"
        assert Reservation.objects.filter(start=start).count() == 1
        assert Schedule.objects.count() == 1

    def test_inversion_counting_before_the_lock_double_books(self, bookables, client_for, monkeypatch):
        """The same interleaving against a count taken BEFORE the lock."""
        bookables.put("r1")
        start = at(weekday_ahead(), 10)
        real_occ = booking_service.occupancy
        early = {}

        def stale_count(bookable_type, bookable_key, s, e, longest):
            return early.setdefault("snapshot", real_occ(bookable_type, bookable_key, s, e, longest))

        # Take the snapshot before the rival writes, as a lock-less check would.
        real_resolve = schedule_service.resolve_bookable

        def resolve_then_snapshot(bookable_type, bookable_key):
            item = real_resolve(bookable_type, bookable_key)
            if "snapshot" not in early:
                stale_count(bookable_type, bookable_key, start, start, __import__("datetime").timedelta(days=1))
            return item

        monkeypatch.setattr(schedule_service, "resolve_bookable", resolve_then_snapshot)
        monkeypatch.setattr(booking_service, "occupancy", stale_count)
        mine, rival = self._interleave(monkeypatch, client_for, start)
        assert (mine.status_code, rival.status_code) == (201, 201)
        assert Reservation.objects.filter(start=start).count() == 2

    def test_a_schedule_row_created_concurrently_is_reused(self, bookables, monkeypatch):
        bookables.put("r1")
        u1, _ = _users()
        manager = Schedule.objects
        real_sfu = type(manager).select_for_update
        state = {"raced": False}

        def stale_first_read(self, *args, **kwargs):
            if not state["raced"]:
                state["raced"] = True
                Schedule.objects.create(bookable_type="room", bookable_key="r1", explicit=False)
                return Schedule.objects.none()
            return real_sfu(self, *args, **kwargs)

        monkeypatch.setattr(type(manager), "select_for_update", stale_first_read)
        booking_service.book(
            u1, idempotency_key="00000000-0000-0000-0000-000000000002",
            bookable_type="room", bookable_key="r1", start=at(weekday_ahead(), 10),
            contact=booking_service.Contact(name="A", phone="1"),
        )
        assert state["raced"] and Schedule.objects.count() == 1
        assert Reservation.objects.count() == 1
