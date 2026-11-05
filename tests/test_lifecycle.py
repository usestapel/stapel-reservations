"""Customer and provider lifecycle over HTTP: windows, scopes, the agenda."""
import datetime as dt

import pytest

from stapel_reservations.models import Reservation

from .factories import make_reservation
from .timing import UTC, V1

pytestmark = pytest.mark.django_db


def now():
    return dt.datetime.now(UTC)


def cancel(client, r):
    return client.post(f"{V1}/reservations/{r.pk}/cancel/")


def provider_move(client, r, to, reason=""):
    return client.post(f"{V1}/provider/reservations/{r.pk}/transition/",
                       {"to": to, "reason": reason}, format="json")


class TestCustomerCancel:
    def test_inside_the_window(self, client_for, user, captured_events):
        r = make_reservation(user, start=now() + dt.timedelta(days=2))
        resp = cancel(client_for(user), r)
        assert resp.status_code == 200 and resp.json()["status"] == "cancelled_by_customer"
        assert resp.json()["cancellable"] is False
        (evt,) = [e for e in captured_events if e.event_type == "reservations.reservation.status_changed"]
        assert evt.payload["actor"] == "customer"

    def test_outside_the_window_is_409(self, client_for, user):
        r = make_reservation(user, start=now() + dt.timedelta(hours=5))  # window = 1440 min
        resp = cancel(client_for(user), r)
        assert resp.status_code == 409
        assert resp.json()["localizable_error"] == "error.409.cancellation_window_closed"
        assert Reservation.objects.get(pk=r.pk).status == "confirmed"

    def test_window_edge(self, client_for, user):
        r_ok = make_reservation(user, start=now() + dt.timedelta(minutes=1440, seconds=30))
        r_late = make_reservation(user, start=now() + dt.timedelta(minutes=1439))
        assert cancel(client_for(user), r_ok).status_code == 200
        assert cancel(client_for(user), r_late).status_code == 409

    def test_cancellable_flag_reflects_the_window(self, client_for, user):
        r = make_reservation(user, start=now() + dt.timedelta(hours=5))
        assert client_for(user).get(f"{V1}/reservations/{r.pk}/").json()["cancellable"] is False


class TestProvider:
    def test_provider_cancels_any_time(self, client_for, provider, user):
        r = make_reservation(user, seller=provider, start=now() + dt.timedelta(hours=1))
        resp = provider_move(client_for(provider), r, "cancelled_by_provider", "sick")
        assert resp.status_code == 200 and resp.json()["status"] == "cancelled_by_provider"
        assert Reservation.objects.get(pk=r.pk).cancel_reason == "sick"

    def test_no_show_only_after_start(self, client_for, provider, user):
        future = make_reservation(user, seller=provider, start=now() + dt.timedelta(hours=1))
        past = make_reservation(user, seller=provider, start=now() - dt.timedelta(minutes=5))
        assert provider_move(client_for(provider), future, "no_show").status_code == 409
        assert provider_move(client_for(provider), past, "no_show").status_code == 200

    def test_confirm_pending(self, client_for, provider, user):
        r = make_reservation(user, seller=provider, status="pending")
        assert provider_move(client_for(provider), r, "confirmed").json()["status"] == "confirmed"

    def test_stranger_gets_404(self, client_for, other_user, user):
        r = make_reservation(user, seller="someone-else")
        resp = provider_move(client_for(other_user), r, "cancelled_by_provider")
        assert resp.status_code == 404
        assert resp.json()["localizable_error"] == "error.404.reservation_not_found"

    def test_staff_bypass_on_provider_actions(self, client_for, staff, user, captured_events):
        r = make_reservation(user, seller="someone-else")
        assert provider_move(client_for(staff), r, "cancelled_by_provider").status_code == 200
        evt = [e for e in captured_events if e.event_type == "reservations.reservation.status_changed"][0]
        assert evt.payload["actor"] == "staff"

    def test_guest_cannot_use_provider_endpoints(self, client_for, guest, user):
        r = make_reservation(user, seller=guest)
        resp = provider_move(client_for(guest), r, "cancelled_by_provider")
        assert resp.status_code == 403
        assert resp.json()["localizable_error"] == "error.403.provider_requires_account"
        agenda = client_for(guest).get(f"{V1}/provider/agenda/")
        assert agenda.status_code == 403
        assert Reservation.objects.get(pk=r.pk).status == "confirmed"

    def test_only_provider_targets_are_accepted(self, client_for, provider, user):
        r = make_reservation(user, seller=provider)
        assert provider_move(client_for(provider), r, "completed").status_code == 400


class TestCustomerScope:
    def test_foreign_reservation_is_404_like_absent(self, client_for, user, other_user):
        r = make_reservation(user)
        c = client_for(other_user)
        foreign = c.get(f"{V1}/reservations/{r.pk}/")
        absent = c.get(f"{V1}/reservations/999999/")
        assert foreign.status_code == absent.status_code == 404
        assert foreign.json()["localizable_error"] == absent.json()["localizable_error"]
        assert cancel(c, r).status_code == 404

    def test_no_staff_bypass_on_customer_reads(self, client_for, staff, user):
        r = make_reservation(user)
        assert client_for(staff).get(f"{V1}/reservations/{r.pk}/").status_code == 404

    def test_history_is_mine_newest_first_and_paginated(self, client_for, user, other_user):
        mine = [make_reservation(user) for _ in range(3)]
        make_reservation(other_user)
        c = client_for(user)
        first = c.get(f"{V1}/reservations/?limit=2").json()
        assert [i["id"] for i in first["items"]] == [mine[2].pk, mine[1].pk]
        assert first["has_next"] is True and isinstance(first["next_anchor"], str)
        second = c.get(f"{V1}/reservations/?limit=2&anchor={first['next_anchor']}").json()
        assert [i["id"] for i in second["items"]] == [mine[0].pk]
        assert second["has_next"] is False

    def test_status_filter(self, client_for, user):
        make_reservation(user, status="cancelled_by_customer")
        keep = make_reservation(user)
        body = client_for(user).get(f"{V1}/reservations/?status=confirmed").json()
        assert [i["id"] for i in body["items"]] == [keep.pk]

    def test_bad_anchor_reads_as_the_head(self, client_for, user):
        make_reservation(user)
        assert client_for(user).get(f"{V1}/reservations/?anchor=abc").status_code == 200


class TestAgenda:
    def test_agenda_is_mine_ordered_by_start_with_keyset(self, client_for, provider, user):
        base = now() + dt.timedelta(days=3)
        late = make_reservation(user, seller=provider, start=base + dt.timedelta(hours=2))
        same_a = make_reservation(user, seller=provider, start=base)
        same_b = make_reservation(user, seller=provider, start=base)
        make_reservation(user, seller="someone-else", start=base)
        c = client_for(provider)
        first = c.get(f"{V1}/provider/agenda/?limit=2").json()
        assert [i["id"] for i in first["items"]] == [same_a.pk, same_b.pk]
        assert first["has_next"] is True
        second = c.get(f"{V1}/provider/agenda/?limit=2&anchor={first['next_anchor']}").json()
        assert [i["id"] for i in second["items"]] == [late.pk]
        assert second["has_next"] is False and second["has_prev"] is True
        back = c.get(f"{V1}/provider/agenda/?limit=2&direction=prev&anchor={second['prev_anchor']}").json()
        assert [i["id"] for i in back["items"]] == [same_a.pk, same_b.pk]

    def test_agenda_range_and_status(self, client_for, provider, user):
        base = now() + dt.timedelta(days=3)
        inside = make_reservation(user, seller=provider, start=base)
        make_reservation(user, seller=provider, start=base + dt.timedelta(days=5))
        make_reservation(user, seller=provider, start=base, status="cancelled_by_provider")
        c = client_for(provider)
        params = {"start": (base - dt.timedelta(hours=1)).isoformat(),
                  "end": (base + dt.timedelta(days=1)).isoformat(), "status": "confirmed"}
        body = c.get(f"{V1}/provider/agenda/", params).json()
        assert [i["id"] for i in body["items"]] == [inside.pk]

    def test_agenda_refuses_anonymous(self, api_client):
        assert api_client.get(f"{V1}/provider/agenda/").status_code in (401, 403)
