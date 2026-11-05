"""Action subscriptions of stapel-reservations.

Handlers are idempotent: delivery is at-least-once.

- ``user.merged`` (stapel-auth) — a guest was folded into an account on
  sign-in: its reservations (as customer and as provider) and its schedules
  follow it.
- ``payment.completed`` (a payment provider; billing ask B1, or the mock) —
  only ``reference_type == "reservation"`` is ours.
- ``user.deleted`` / ``gdpr.erasure.requested`` are answered by
  ``register_gdpr_owner`` (``apps.py``), not here.
"""
import json
import logging
from pathlib import Path

from django.db import transaction
from stapel_core.comm import on_action

logger = logging.getLogger(__name__)

_CONSUMES = Path(__file__).resolve().parent / "schemas" / "consumes"


def _schema(name: str) -> dict:
    return json.loads((_CONSUMES / f"{name}.json").read_text(encoding="utf-8"))


@on_action("user.merged", schema=_schema("user.merged"))
def handle_user_merged(event):
    """Re-parent the guest's reservations and schedules to the surviving account."""
    from .services.reservations import merge_users

    payload = event.payload or {}
    from_user_id = str(payload.get("from_user_id") or "")
    into_user_id = str(payload.get("into_user_id") or "")
    if not from_user_id or not into_user_id:
        logger.error("user.merged without from/into user id: %s", event.event_id)
        return
    if from_user_id == into_user_id:
        return
    with transaction.atomic():
        moved = merge_users(from_user_id, into_user_id)
    if any(moved.values()):
        logger.info("user.merged %s -> %s: %s", from_user_id, into_user_id, moved)


@on_action("payment.completed", schema=_schema("payment.completed"))
def handle_payment_completed(event):
    """Mark a reservation paid, or send it to review when the amount disagrees."""
    from .services.reservations import apply_payment

    outcome = apply_payment(event.payload or {})
    if outcome not in ("ignored", "duplicate"):
        logger.info("payment.completed %s: %s", event.event_id, outcome)
