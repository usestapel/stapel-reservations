"""GET/PUT schedule: the default until saved, the provider's to replace."""
import datetime as dt

import pytest

from stapel_reservations.models import Schedule

from .timing import schedule_body, schedule_url

pytestmark = pytest.mark.django_db


class TestRead:
    def test_no_schedule_yet_is_the_default_never_404(self, api_client):
        resp = api_client.get(schedule_url("r1"))
        assert resp.status_code == 200
        body = resp.json()
        assert body["exists"] is False
        assert body["timezone"] == "UTC"
        assert body["duration_minutes"] == 60
        assert [r["weekday"] for r in body["rules"]] == [0, 1, 2, 3, 4]
        assert body["exceptions"] == []

    def test_read_makes_no_comm_call(self, api_client, bookables):
        bookables.fail = True
        assert api_client.get(schedule_url("r1")).status_code == 200
        assert bookables.calls == []

    def test_unknown_type_is_400(self, api_client):
        resp = api_client.get(schedule_url("r1", bookable_type="boat"))
        assert resp.status_code == 400
        assert resp.json()["localizable_error"] == "error.400.bookable_type_unknown"

    def test_default_values_come_from_settings(self, api_client, settings):
        settings.STAPEL_RESERVATIONS = {
            **settings.STAPEL_RESERVATIONS,
            "DEFAULT_SCHEDULE": {"duration_minutes": 30, "slot_step_minutes": 30},
        }
        assert api_client.get(schedule_url("r1")).json()["duration_minutes"] == 30


class TestUpsert:
    def test_provider_saves_and_reads_back(self, client_for, provider, bookables):
        bookables.put("r1")
        body = schedule_body(
            timezone="Europe/Berlin", capacity=3,
            exceptions=[{"date": "2026-12-24", "windows": []},
                        {"date": "2026-12-31", "windows": [{"start_local": "10:00", "end_local": "13:00"}]}],
        )
        resp = client_for(provider).put(schedule_url("r1"), body, format="json")
        assert resp.status_code == 200, resp.content
        data = resp.json()
        assert data["exists"] is True and data["capacity"] == 3
        assert data["timezone"] == "Europe/Berlin"
        assert [e["date"] for e in data["exceptions"]] == ["2026-12-24", "2026-12-31"]
        row = Schedule.objects.get()
        assert row.explicit and row.owner_id == str(provider.pk)

    def test_put_replaces_exceptions(self, client_for, provider, bookables):
        bookables.put("r1")
        c = client_for(provider)
        c.put(schedule_url("r1"), schedule_body(exceptions=[{"date": "2026-12-24", "windows": []}]), format="json")
        resp = c.put(schedule_url("r1"), schedule_body(), format="json")
        assert resp.json()["exceptions"] == []

    def test_a_stranger_gets_404(self, auth_client, bookables):
        bookables.put("r1")
        resp = auth_client.put(schedule_url("r1"), schedule_body(), format="json")
        assert resp.status_code == 404
        assert resp.json()["localizable_error"] == "error.404.bookable_not_found"
        assert not Schedule.objects.exists()

    def test_staff_may_save_any(self, client_for, staff, bookables):
        bookables.put("r1")
        assert client_for(staff).put(schedule_url("r1"), schedule_body(), format="json").status_code == 200

    def test_guest_session_is_refused(self, client_for, guest, bookables):
        bookables.put("r1", seller_id=str(guest.pk))
        resp = client_for(guest).put(schedule_url("r1"), schedule_body(), format="json")
        assert resp.status_code == 403
        assert resp.json()["localizable_error"] == "error.403.provider_requires_account"
        assert not Schedule.objects.exists()

    def test_anonymous_is_refused(self, api_client, bookables):
        bookables.put("r1")
        assert api_client.put(schedule_url("r1"), schedule_body(), format="json").status_code in (401, 403)

    def test_invalid_timezone_is_400(self, client_for, provider, bookables):
        bookables.put("r1")
        resp = client_for(provider).put(schedule_url("r1"), schedule_body(timezone="Mars/Base"), format="json")
        assert resp.status_code == 400
        assert resp.json()["localizable_error"] == "error.400.schedule_invalid_timezone"

    def test_overlapping_rules_are_400(self, client_for, provider, bookables):
        bookables.put("r1")
        rules = [{"weekday": 0, "start_local": "09:00", "end_local": "12:00"},
                 {"weekday": 0, "start_local": "11:00", "end_local": "13:00"}]
        resp = client_for(provider).put(schedule_url("r1"), schedule_body(rules=rules), format="json")
        assert resp.status_code == 400
        assert resp.json()["localizable_error"] == "error.400.schedule_rules_overlap"

    def test_window_ending_before_start_is_400(self, client_for, provider, bookables):
        bookables.put("r1")
        rules = [{"weekday": 0, "start_local": "12:00", "end_local": "09:00"}]
        resp = client_for(provider).put(schedule_url("r1"), schedule_body(rules=rules), format="json")
        assert resp.status_code == 400

    def test_duplicate_exception_dates_are_400(self, client_for, provider, bookables):
        bookables.put("r1")
        exc = [{"date": "2026-12-24", "windows": []}, {"date": "2026-12-24", "windows": []}]
        resp = client_for(provider).put(schedule_url("r1"), schedule_body(exceptions=exc), format="json")
        assert resp.status_code == 400

    def test_bounds_are_field_errors(self, client_for, provider, bookables):
        bookables.put("r1")
        c = client_for(provider)
        assert c.put(schedule_url("r1"), schedule_body(capacity=0), format="json").status_code == 400
        assert c.put(schedule_url("r1"), schedule_body(duration_minutes=4), format="json").status_code == 400
        assert c.put(schedule_url("r1"), schedule_body(horizon_days=366), format="json").status_code == 400
        rules = [{"weekday": 0, "start_local": "09:00", "end_local": "09:30"}] * 43
        assert c.put(schedule_url("r1"), schedule_body(rules=rules), format="json").status_code == 400

    def test_unknown_key_is_400(self, client_for, provider, bookables):
        resp = client_for(provider).put(schedule_url("nope"), schedule_body(), format="json")
        assert resp.status_code == 400
        assert resp.json()["localizable_error"] == "error.400.bookable_unknown"

    def test_resolver_unreachable_is_503(self, client_for, provider, bookables):
        bookables.fail = True
        resp = client_for(provider).put(schedule_url("r1"), schedule_body(), format="json")
        assert resp.status_code == 503
        assert resp.json()["localizable_error"] == "error.503.bookable_unavailable"

    def test_saving_over_an_implicit_lock_row(self, client_for, provider, bookables):
        """A bookable that was booked on the default has an implicit row; saving adopts it."""
        bookables.put("r1")
        Schedule.objects.create(bookable_type="room", bookable_key="r1", explicit=False)
        resp = client_for(provider).put(schedule_url("r1"), schedule_body(capacity=2), format="json")
        assert resp.json()["exists"] is True
        assert Schedule.objects.count() == 1


def test_exception_date_round_trips_as_a_date(client_for, provider, bookables):
    bookables.put("r1")
    day = dt.date(2027, 1, 1)
    body = schedule_body(exceptions=[{"date": day.isoformat(), "windows": []}])
    client_for(provider).put(schedule_url("r1"), body, format="json")
    assert Schedule.objects.get().exceptions.get().date == day
