"""GET slots/: computed on read, complete for the range, zero comm calls."""
import datetime as dt

import pytest

from stapel_reservations.models import Schedule, ScheduleException

from .factories import make_reservation
from .timing import UTC, at, book, slots_url, weekday_ahead

pytestmark = pytest.mark.django_db


def day_range(day, days=1):
    start = at(day, 0)
    return {"start": start.isoformat(), "end": (start + dt.timedelta(days=days)).isoformat()}


def slot_for(body, start):
    return next(s for s in body["slots"] if s["start"].startswith(start.strftime("%Y-%m-%dT%H:%M")))


class TestShape:
    def test_default_schedule_offers_weekday_hours(self, api_client):
        day = weekday_ahead()
        resp = api_client.get(slots_url("r1"), day_range(day))
        assert resp.status_code == 200, resp.content
        body = resp.json()
        assert body["timezone"] == "UTC" and body["duration_minutes"] == 60
        assert body["truncated"] is False
        assert [s["start"][11:16] for s in body["slots"]] == [f"{h:02d}:00" for h in range(9, 18)]
        assert all(s["capacity"] == 1 and s["available"] == 1 and s["bookable"] for s in body["slots"])

    def test_default_range_is_today_plus_14_days(self, api_client):
        body = api_client.get(slots_url("r1")).json()
        starts = [dt.datetime.fromisoformat(s["start"]) for s in body["slots"]]
        today = dt.datetime.now(UTC).date()
        assert starts and starts[0].date() >= today
        assert starts[-1].date() < today + dt.timedelta(days=14)

    def test_unknown_type_is_400(self, api_client):
        assert api_client.get(slots_url("r1", bookable_type="boat")).status_code == 400

    def test_range_longer_than_max_is_400(self, api_client):
        resp = api_client.get(slots_url("r1"), day_range(weekday_ahead(), days=32))
        assert resp.status_code == 400
        assert resp.json()["localizable_error"] == "error.400.slot_range_invalid"

    def test_31_days_is_allowed(self, api_client):
        """Inversion of the cap: the limit itself passes."""
        assert api_client.get(slots_url("r1"), day_range(weekday_ahead(1), days=31)).status_code == 200

    def test_end_before_start_is_400(self, api_client):
        day = weekday_ahead()
        resp = api_client.get(slots_url("r1"), {"start": at(day, 10).isoformat(), "end": at(day, 9).isoformat()})
        assert resp.status_code == 400

    def test_beyond_the_horizon_is_400(self, api_client):
        far = dt.datetime.now(UTC).date() + dt.timedelta(days=70)
        resp = api_client.get(slots_url("r1"), day_range(far))
        assert resp.status_code == 400
        assert resp.json()["localizable_error"] == "error.400.range_exceeds_horizon"

    def test_malformed_instant_is_400(self, api_client):
        assert api_client.get(slots_url("r1"), {"start": "tomorrow"}).status_code == 400

    def test_capacity_axis_is_a_partial_default_schedule(self, api_client, settings):
        """The DEFAULT_SCHEDULE.capacity axis is set as a one-key dict: the
        capacity changes and the rest of the built-in schedule stays."""
        settings.STAPEL_RESERVATIONS = {**settings.STAPEL_RESERVATIONS, "DEFAULT_SCHEDULE": {"capacity": 12}}
        body = api_client.get(slots_url("r1"), day_range(weekday_ahead())).json()
        assert body["duration_minutes"] == 60 and len(body["slots"]) == 9
        assert all(s["capacity"] == 12 and s["available"] == 12 for s in body["slots"])

    def test_default_disabled_offers_nothing(self, api_client, settings):
        settings.STAPEL_RESERVATIONS = {**settings.STAPEL_RESERVATIONS, "DEFAULT_SCHEDULE_ENABLED": False}
        body = api_client.get(slots_url("r1"), day_range(weekday_ahead())).json()
        assert body["slots"] == []


class TestAvailability:
    def test_a_holding_reservation_takes_the_seat(self, api_client, user):
        day = weekday_ahead()
        make_reservation(user, start=at(day, 10), key="r1")
        body = api_client.get(slots_url("r1"), day_range(day)).json()
        taken = slot_for(body, at(day, 10))
        assert taken["available"] == 0 and taken["bookable"] is False
        assert slot_for(body, at(day, 11))["available"] == 1

    def test_cancelled_reservations_do_not_hold(self, api_client, user):
        day = weekday_ahead()
        make_reservation(user, start=at(day, 10), key="r1", status="cancelled_by_customer")
        assert slot_for(api_client.get(slots_url("r1"), day_range(day)).json(), at(day, 10))["available"] == 1

    def test_other_bookables_do_not_count(self, api_client, user):
        day = weekday_ahead()
        make_reservation(user, start=at(day, 10), key="r2")
        assert slot_for(api_client.get(slots_url("r1"), day_range(day)).json(), at(day, 10))["available"] == 1

    def test_capacity_counts_down(self, api_client, user):
        day = weekday_ahead()
        Schedule.objects.create(bookable_type="room", bookable_key="r1", capacity=3,
                                rules=[{"weekday": d, "start_local": "09:00", "end_local": "18:00"}
                                       for d in range(7)])
        make_reservation(user, start=at(day, 10), key="r1")
        make_reservation(user, start=at(day, 10), key="r1")
        taken = slot_for(api_client.get(slots_url("r1"), day_range(day)).json(), at(day, 10))
        assert taken == {**taken, "capacity": 3, "available": 1, "bookable": True}

    def test_an_exception_closes_the_day(self, api_client):
        day = weekday_ahead()
        row = Schedule.objects.create(bookable_type="room", bookable_key="r1",
                                      rules=[{"weekday": d, "start_local": "09:00", "end_local": "18:00"}
                                             for d in range(7)])
        ScheduleException.objects.create(schedule=row, date=day, windows=[])
        body = api_client.get(slots_url("r1"), day_range(day, days=2)).json()
        assert {s["start"][:10] for s in body["slots"]} == {(day + dt.timedelta(days=1)).isoformat()}

    def test_lead_time_marks_near_slots_unbookable(self, api_client, settings):
        settings.STAPEL_RESERVATIONS = {
            **settings.STAPEL_RESERVATIONS,
            "DEFAULT_SCHEDULE": {"rules": [{"weekday": d, "start_local": "00:00", "end_local": "24:00"}
                                           for d in range(7)],
                                 "lead_time_minutes": 180},
        }
        now = dt.datetime.now(UTC)
        body = api_client.get(slots_url("r1"), {"start": now.isoformat(),
                                                 "end": (now + dt.timedelta(hours=6)).isoformat()}).json()
        for slot in body["slots"]:
            start = dt.datetime.fromisoformat(slot["start"])
            assert slot["bookable"] is (start >= now + dt.timedelta(minutes=180)), slot
        assert any(s["bookable"] for s in body["slots"]) and not all(s["bookable"] for s in body["slots"])


class TestZeroCommRead:
    def test_reading_slots_calls_nothing(self, api_client, bookables, client_for, user, monkeypatch):
        bookables.put("r1")
        day = weekday_ahead()
        assert book(client_for(user), "r1", at(day, 10)).status_code == 201

        import stapel_core.comm as comm
        import stapel_core.comm.functions as functions

        calls = []
        real_call = functions.call

        def spy(name, payload=None, **kwargs):
            calls.append(name)
            return real_call(name, payload, **kwargs)

        monkeypatch.setattr(functions, "call", spy)
        monkeypatch.setattr(comm, "call", spy)
        bookables.calls.clear()
        bookables.fail = True  # an owner that is down must not matter

        resp = api_client.get(slots_url("r1"), day_range(day))
        assert resp.status_code == 200
        assert slot_for(resp.json(), at(day, 10))["available"] == 0
        assert calls == [] and bookables.calls == []

    def test_the_spy_sees_a_call_when_there_is_one(self, bookables, client_for, user, monkeypatch):
        """Inversion: the same spy does see the resolver on a booking."""
        bookables.put("r1")
        import stapel_core.comm as comm

        calls = []
        real_call = comm.call

        def spy(name, payload=None, **kwargs):
            calls.append(name)
            return real_call(name, payload, **kwargs)

        monkeypatch.setattr(comm, "call", spy)
        book(client_for(user), "r1", at(weekday_ahead(), 10))
        assert calls == ["reservations_test.bookables"]
