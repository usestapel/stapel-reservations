"""POST reservations/: grid, lead/horizon edges, guests, idempotency, refusals."""
import datetime as dt
import uuid

import pytest

from stapel_reservations.models import BookingAttempt, Reservation, Schedule, ScheduleException

from .factories import make_reservation
from .timing import UTC, V1, at, book, weekday_ahead

pytestmark = pytest.mark.django_db


def err(resp):
    return resp.json()["localizable_error"]


def all_day_default(settings, **extra):
    settings.STAPEL_RESERVATIONS = {
        **settings.STAPEL_RESERVATIONS,
        "DEFAULT_SCHEDULE": {
            "rules": [{"weekday": d, "start_local": "00:00", "end_local": "24:00"} for d in range(7)],
            **extra,
        },
    }


class TestHappyPath:
    def test_book_answers_201_confirmed_with_snapshot(self, auth_client, bookables, provider):
        bookables.put("r1", price="40.00")
        start = at(weekday_ahead(), 10)
        resp = book(auth_client, "r1", start, comment="quiet room")
        assert resp.status_code == 201, resp.content
        body = resp.json()
        assert body["status"] == "confirmed" and body["payment_status"] == "unpaid"
        assert body["title"] == "Room r1" and body["amount"] == "40.00" and body["currency"] == "USD"
        assert dt.datetime.fromisoformat(body["start"]) == start
        assert dt.datetime.fromisoformat(body["end"]) == start + dt.timedelta(hours=1)
        assert body["contact"]["name"] == "Ann" and body["comment"] == "quiet room"
        assert body["cancellable"] is True
        assert len(body["number"]) == 15 and body["number"][8] == "-"
        row = Reservation.objects.get()
        assert row.seller_id == str(provider.pk)
        assert Schedule.objects.get().explicit is False  # the lock anchor of a default bookable

    def test_manual_confirmation_starts_pending(self, auth_client, bookables, settings):
        settings.STAPEL_RESERVATIONS = {**settings.STAPEL_RESERVATIONS, "AUTO_CONFIRM": False}
        bookables.put("r1")
        assert book(auth_client, "r1", at(weekday_ahead(), 10)).json()["status"] == "pending"

    def test_replay_answers_200_with_the_same_row(self, auth_client, bookables):
        bookables.put("r1")
        key = uuid.uuid4()
        start = at(weekday_ahead(), 10)
        first = book(auth_client, "r1", start, idempotency_key=key)
        again = book(auth_client, "r1", start, idempotency_key=key)
        assert (first.status_code, again.status_code) == (201, 200)
        assert again.json()["id"] == first.json()["id"]
        assert Reservation.objects.count() == 1 and BookingAttempt.objects.count() == 1

    def test_free_reservation(self, auth_client, bookables, settings):
        settings.STAPEL_RESERVATIONS = {**settings.STAPEL_RESERVATIONS, "PAYMENT": "mock"}
        bookables.put("r1", price=None)
        body = book(auth_client, "r1", at(weekday_ahead(), 10)).json()
        assert body["amount"] is None and body["currency"] is None
        assert body["payment_status"] == "unpaid"

    def test_booked_event_carries_no_contact(self, auth_client, bookables, captured_events):
        bookables.put("r1")
        book(auth_client, "r1", at(weekday_ahead(), 10))
        (event,) = [e for e in captured_events if e.event_type == "reservations.reservation.booked"]
        assert event.payload["status"] == "confirmed"
        assert not {"contact", "contact_name", "contact_phone", "phone"} & set(event.payload)

    def test_notifications_go_to_customer_and_provider(self, auth_client, bookables, user, provider,
                                                      monkeypatch, django_capture_on_commit_callbacks):
        sent = []
        import stapel_core.notifications.publish as publish

        monkeypatch.setattr(publish, "request_notification",
                            lambda t, user_id=None, **kw: sent.append((t, user_id)) or True)
        bookables.put("r1")
        with django_capture_on_commit_callbacks(execute=True):
            book(auth_client, "r1", at(weekday_ahead(), 10))
        assert ("reservations.booked", str(user.pk)) in sent
        assert ("reservations.new_for_provider", str(provider.pk)) in sent


class TestGrid:
    def test_start_off_the_grid_is_400(self, auth_client, bookables):
        bookables.put("r1")
        resp = book(auth_client, "r1", at(weekday_ahead(), 10, 30))
        assert resp.status_code == 400 and err(resp) == "error.400.start_not_on_grid"

    def test_weekend_is_off_the_grid(self, auth_client, bookables):
        bookables.put("r1")
        day = weekday_ahead()
        while day.weekday() != 5:
            day += dt.timedelta(days=1)
        assert err(book(auth_client, "r1", at(day, 10))) == "error.400.start_not_on_grid"

    def test_start_in_the_past_is_400(self, auth_client, bookables):
        bookables.put("r1")
        resp = book(auth_client, "r1", at(dt.datetime.now(UTC).date() - dt.timedelta(days=3), 10))
        assert resp.status_code == 400 and err(resp) == "error.400.start_in_past"

    def test_exception_closed_day_is_409(self, auth_client, bookables):
        bookables.put("r1")
        day = weekday_ahead()
        row = Schedule.objects.create(bookable_type="room", bookable_key="r1",
                                      rules=[{"weekday": d, "start_local": "09:00", "end_local": "18:00"}
                                             for d in range(7)])
        ScheduleException.objects.create(schedule=row, date=day, windows=[])
        resp = book(auth_client, "r1", at(day, 10))
        assert resp.status_code == 409 and err(resp) == "error.409.slot_not_offered"

    def test_default_disabled_is_409(self, auth_client, bookables, settings):
        settings.STAPEL_RESERVATIONS = {**settings.STAPEL_RESERVATIONS, "DEFAULT_SCHEDULE_ENABLED": False}
        bookables.put("r1")
        assert err(book(auth_client, "r1", at(weekday_ahead(), 10))) == "error.409.slot_not_offered"


class TestLeadAndHorizon:
    def _next_hour(self, after):
        t = after.replace(minute=0, second=0, microsecond=0) + dt.timedelta(hours=1)
        return t

    def test_inside_lead_time_is_409_and_just_outside_is_201(self, auth_client, bookables, settings):
        all_day_default(settings, lead_time_minutes=120)
        bookables.put("r1")
        now = dt.datetime.now(UTC)
        too_soon = self._next_hour(now + dt.timedelta(minutes=60))   # < now + 120 min
        ok = self._next_hour(now + dt.timedelta(minutes=121))        # >= now + 120 min
        assert too_soon < now + dt.timedelta(minutes=120) <= ok
        resp = book(auth_client, "r1", too_soon)
        assert resp.status_code == 409 and err(resp) == "error.409.slot_not_offered"
        assert book(auth_client, "r1", ok).status_code == 201

    def test_horizon_edge(self, auth_client, bookables, settings):
        all_day_default(settings, horizon_days=3, lead_time_minutes=0)
        bookables.put("r1")
        now = dt.datetime.now(UTC)
        last_hour = (now + dt.timedelta(days=3)).replace(minute=0, second=0, microsecond=0)
        inside = last_hour - dt.timedelta(hours=1)
        beyond = last_hour + dt.timedelta(hours=1)
        assert book(auth_client, "r1", inside).status_code == 201
        resp = book(auth_client, "r1", beyond)
        assert resp.status_code == 409 and err(resp) == "error.409.slot_not_offered"


class TestRefusals:
    def test_guest_is_403_by_default(self, client_for, guest, bookables):
        bookables.put("r1")
        resp = book(client_for(guest), "r1", at(weekday_ahead(), 10))
        assert resp.status_code == 403 and err(resp) == "error.403.booking_requires_account"
        assert not Reservation.objects.exists()

    def test_guest_books_when_the_switch_is_off(self, client_for, guest, bookables, settings):
        settings.STAPEL_RESERVATIONS = {**settings.STAPEL_RESERVATIONS, "BOOKING_REQUIRES_ACCOUNT": False}
        bookables.put("r1")
        assert book(client_for(guest), "r1", at(weekday_ahead(), 10)).status_code == 201

    def test_anonymous_without_session_is_refused(self, api_client, bookables):
        bookables.put("r1")
        assert book(api_client, "r1", at(weekday_ahead(), 10)).status_code in (401, 403)

    def test_unknown_type_is_400(self, auth_client, bookables):
        resp = book(auth_client, "r1", at(weekday_ahead(), 10), bookable_type="boat")
        assert err(resp) == "error.400.bookable_type_unknown"

    def test_unknown_key_is_400(self, auth_client, bookables):
        assert err(book(auth_client, "nope", at(weekday_ahead(), 10))) == "error.400.bookable_unknown"

    def test_unavailable_is_409(self, auth_client, bookables):
        bookables.put("r1", available=False)
        resp = book(auth_client, "r1", at(weekday_ahead(), 10))
        assert resp.status_code == 409 and err(resp) == "error.409.bookable_unavailable"

    def test_resolver_unreachable_is_503(self, auth_client, bookables):
        bookables.put("r1")
        bookables.fail = True
        resp = book(auth_client, "r1", at(weekday_ahead(), 10))
        assert resp.status_code == 503 and err(resp) == "error.503.bookable_unavailable"
        assert not Reservation.objects.exists()

    def test_malformed_resolver_answer_is_503(self, auth_client, bookables):
        bookables.put("r1", price="12.345")
        assert book(auth_client, "r1", at(weekday_ahead(), 10)).status_code == 503

    def test_too_many_active_is_429(self, auth_client, bookables, user, settings):
        settings.STAPEL_RESERVATIONS = {**settings.STAPEL_RESERVATIONS, "MAX_ACTIVE_PER_CUSTOMER": 2}
        bookables.put("r1")
        day = weekday_ahead()
        assert book(auth_client, "r1", at(day, 10)).status_code == 201
        assert book(auth_client, "r1", at(day, 11)).status_code == 201
        resp = book(auth_client, "r1", at(day, 12))
        assert resp.status_code == 429 and err(resp) == "error.429.too_many_active_reservations"

    def test_cancelled_ones_do_not_count_toward_the_cap(self, auth_client, bookables, user, settings):
        settings.STAPEL_RESERVATIONS = {**settings.STAPEL_RESERVATIONS, "MAX_ACTIVE_PER_CUSTOMER": 1}
        bookables.put("r1")
        make_reservation(user, key="r9", status="cancelled_by_customer")
        assert book(auth_client, "r1", at(weekday_ahead(), 10)).status_code == 201

    def test_contact_is_required(self, auth_client, bookables):
        bookables.put("r1")
        resp = auth_client.post(f"{V1}/reservations/", {
            "idempotency_key": str(uuid.uuid4()), "bookable_type": "room", "bookable_key": "r1",
            "start": at(weekday_ahead(), 10).isoformat(),
        }, format="json")
        assert resp.status_code == 400


class TestCapacity:
    def test_capacity_three_third_ok_fourth_409(self, client_for, bookables, provider):
        from django.contrib.auth import get_user_model

        bookables.put("r1")
        client_for(provider).put(f"{V1}/bookables/room/r1/schedule/", {
            "timezone": "UTC", "duration_minutes": 60, "slot_step_minutes": 60, "capacity": 3,
            "lead_time_minutes": 60, "horizon_days": 60, "cancel_before_minutes": 1440,
            "rules": [{"weekday": d, "start_local": "09:00", "end_local": "18:00"} for d in range(5)],
        }, format="json")
        start = at(weekday_ahead(), 10)
        users = [get_user_model().objects.create_user(username=f"c{i}", password="x") for i in range(4)]
        codes = [book(client_for(u), "r1", start).status_code for u in users]
        assert codes == [201, 201, 201, 409]
        assert Reservation.objects.filter(start=start).count() == 3

    def test_overlapping_longer_reservation_holds_the_seat(self, auth_client, bookables, user):
        """A 90-minute booking from 09:30 overlaps the 10:00 slot."""
        bookables.put("r1")
        day = weekday_ahead()
        make_reservation(user, key="r1", start=at(day, 9, 30), minutes=90)
        assert err(book(auth_client, "r1", at(day, 10))) == "error.409.slot_full"
