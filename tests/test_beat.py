"""Housekeeping: completion, reminders (deduplicated), attempt purge."""
import datetime as dt

import pytest
from django.core.management import call_command
from django.utils import timezone

from stapel_reservations.beat import (
    COMPLETE_BEAT_KEY,
    PURGE_BEAT_KEY,
    REMINDERS_BEAT_KEY,
    get_reservations_beat_schedule,
)
from stapel_reservations.models import BookingAttempt, Reservation
from stapel_reservations.services import reservations as svc

from .factories import make_reservation


def test_schedule_names_three_tasks():
    entries = get_reservations_beat_schedule()
    assert set(entries) == {REMINDERS_BEAT_KEY, COMPLETE_BEAT_KEY, PURGE_BEAT_KEY}
    assert entries[PURGE_BEAT_KEY]["schedule"] == 86400.0


@pytest.mark.django_db
def test_completion_after_end_plus_an_hour(user, captured_events):
    now = timezone.now()
    old = make_reservation(user, start=now - dt.timedelta(hours=3))           # ended 2h ago
    recent = make_reservation(user, start=now - dt.timedelta(minutes=90))     # ended 30 min ago
    pending = make_reservation(user, start=now - dt.timedelta(hours=3), status="pending")
    assert svc.complete_past() == 1
    assert Reservation.objects.get(pk=old.pk).status == "completed"
    assert Reservation.objects.get(pk=recent.pk).status == "confirmed"
    assert Reservation.objects.get(pk=pending.pk).status == "pending"
    evt = [e for e in captured_events if e.event_type == "reservations.reservation.status_changed"]
    assert evt[0].payload["actor"] == "system"


@pytest.mark.django_db
def test_reminders_are_sent_once(user, monkeypatch):
    sent = []
    import stapel_core.notifications.publish as publish

    monkeypatch.setattr(publish, "request_notification",
                        lambda t, user_id=None, variables=None, **kw: sent.append((t, variables)) or True)
    now = timezone.now()
    due = make_reservation(user, start=now + dt.timedelta(hours=5))
    make_reservation(user, start=now + dt.timedelta(days=3))                       # too far
    make_reservation(user, start=now + dt.timedelta(hours=2), status="cancelled_by_customer")
    assert svc.send_reminders() == 1
    assert svc.send_reminders() == 0
    assert sent[0][0] == "reservations.reminder"
    assert sent[0][1]["dedup_key"] == f"{due.pk}:reminder"
    assert Reservation.objects.get(pk=due.pk).reminder_sent_at is not None


@pytest.mark.django_db
def test_reminders_off_at_zero(user, settings):
    settings.STAPEL_RESERVATIONS = {**settings.STAPEL_RESERVATIONS, "REMINDER_MINUTES_BEFORE": 0}
    make_reservation(user, start=timezone.now() + dt.timedelta(hours=5))
    assert svc.send_reminders() == 0


@pytest.mark.django_db
def test_purge_and_command(user, capsys):
    r = make_reservation(user)
    old = BookingAttempt.objects.create(customer_id=str(user.pk),
                                        idempotency_key="00000000-0000-0000-0000-000000000001",
                                        reservation=r)
    BookingAttempt.objects.filter(pk=old.pk).update(created_at=timezone.now() - dt.timedelta(days=31))
    BookingAttempt.objects.create(customer_id=str(user.pk),
                                  idempotency_key="00000000-0000-0000-0000-000000000002", reservation=r)
    call_command("reservations_housekeeping")
    assert "purged 1" in capsys.readouterr().out
    assert BookingAttempt.objects.count() == 1
