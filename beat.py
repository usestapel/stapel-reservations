"""The housekeeping schedule — shipped by the library.

Wire it in the settings module itself::

    from stapel_reservations.beat import get_reservations_beat_schedule

    CELERY_BEAT_SCHEDULE = {**get_reservations_beat_schedule(), ...}

Three passes: reminders (every 5 minutes), completion of past reservations
(every 15 minutes), the idempotency-row purge (daily). Imports settings and
nothing else, so it is safe from a settings module. Celery is optional:
``manage.py reservations_housekeeping`` runs the same passes from any
scheduler.
"""
from __future__ import annotations

REMINDERS_TASK_NAME = "stapel_reservations.beat.send_reminders"
COMPLETE_TASK_NAME = "stapel_reservations.beat.complete_past_reservations"
PURGE_TASK_NAME = "stapel_reservations.beat.purge_booking_attempts"

REMINDERS_BEAT_KEY = "reservations-send-reminders"
COMPLETE_BEAT_KEY = "reservations-complete-past"
PURGE_BEAT_KEY = "reservations-purge-attempts"

REMINDERS_INTERVAL_SECONDS = 5 * 60
COMPLETE_INTERVAL_SECONDS = 15 * 60
PURGE_INTERVAL_SECONDS = 24 * 60 * 60


def send_reminders() -> int:
    """One reminder pass. A plain callable for hosts without Celery."""
    from .services.reservations import send_reminders as _send

    return _send()


def complete_past_reservations() -> int:
    """Confirmed reservations that ended over an hour ago become completed."""
    from .services.reservations import complete_past

    return complete_past()


def purge_booking_attempts() -> int:
    """Idempotency rows older than ATTEMPT_TTL_DAYS are deleted."""
    from .services.reservations import purge_attempts

    return purge_attempts()


def get_reservations_beat_schedule() -> dict:
    """Beat entries for the three passes. Add to ``CELERY_BEAT_SCHEDULE``."""
    return {
        REMINDERS_BEAT_KEY: {"task": REMINDERS_TASK_NAME, "schedule": float(REMINDERS_INTERVAL_SECONDS)},
        COMPLETE_BEAT_KEY: {"task": COMPLETE_TASK_NAME, "schedule": float(COMPLETE_INTERVAL_SECONDS)},
        PURGE_BEAT_KEY: {"task": PURGE_TASK_NAME, "schedule": float(PURGE_INTERVAL_SECONDS)},
    }


try:  # pragma: no cover - exercised by whichever profile the host installs
    from celery import shared_task
except ImportError:
    pass
else:
    send_reminders = shared_task(name=REMINDERS_TASK_NAME)(send_reminders)
    complete_past_reservations = shared_task(name=COMPLETE_TASK_NAME)(complete_past_reservations)
    purge_booking_attempts = shared_task(name=PURGE_TASK_NAME)(purge_booking_attempts)


__all__ = [
    "COMPLETE_BEAT_KEY",
    "COMPLETE_TASK_NAME",
    "PURGE_BEAT_KEY",
    "PURGE_TASK_NAME",
    "REMINDERS_BEAT_KEY",
    "REMINDERS_TASK_NAME",
    "complete_past_reservations",
    "get_reservations_beat_schedule",
    "purge_booking_attempts",
    "send_reminders",
]
