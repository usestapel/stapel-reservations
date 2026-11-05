"""comm Functions: status, upcoming counts, export."""
import datetime as dt

import pytest
from stapel_core.comm import call

from .factories import make_reservation

pytestmark = pytest.mark.django_db


def test_status(user):
    r = make_reservation(user, seller="p1", amount="12.00")
    out = call("reservations.reservation.status", {"reservation_id": str(r.pk)})
    assert out["status"] == "confirmed" and out["amount"] == "12.00" and out["seller_id"] == "p1"


def test_status_unknown_raises(user):
    with pytest.raises(Exception):
        call("reservations.reservation.status", {"reservation_id": "999999"})


def test_upcoming_count_per_role(user):
    now = dt.datetime.now(dt.timezone.utc)
    make_reservation(user, seller="p1")
    make_reservation(user, seller="p1", start=now - dt.timedelta(days=2))  # ended
    make_reservation(user, seller="p1", status="cancelled_by_customer")
    make_reservation("c2", seller=user)
    assert call("reservations.upcoming_count", {"user_id": str(user.pk)}) == {
        "as_customer": 1, "as_provider": 1}


def test_export_pages_with_a_cursor(user):
    rows = [make_reservation(user) for _ in range(3)]
    first = call("reservations.export", {"limit": 2})
    assert [r["reservation_id"] for r in first["rows"]] == [str(rows[0].pk), str(rows[1].pk)]
    assert first["total"] == 3 and "contact_name" not in first["rows"][0]
    second = call("reservations.export", {"cursor": first["cursor"], "limit": 2})
    assert [r["reservation_id"] for r in second["rows"]] == [str(rows[2].pk)]
    assert second["cursor"] is None
