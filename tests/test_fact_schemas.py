"""Every fact reservations emits is its own and matches the schema file it ships.

Two gates over one defect class (a fact named like another module's, with
another shape):

- every Action this package emits on its real paths is one it declares in
  ``schemas/emits/`` and validates against that file — so reservations never
  emits a foreign fact (``payment.completed`` is stapel-billing's), and a new
  emit without a scenario here fails the coverage assertion;
- no consumer-side schema reaches the action registry: before stapel-core
  0.96 ``on_action(schema=)`` wrote into the one per-name registry the
  EMITTER is validated against.
"""
import datetime as dt
import json
from pathlib import Path

import jsonschema
import pytest

from stapel_reservations.models import Reservation

from .timing import UTC, V1, at, book, weekday_ahead

pytestmark = pytest.mark.django_db

ROOT = Path(__file__).resolve().parent.parent
EMITS = ROOT / "schemas" / "emits"
CONSUMES = ROOT / "schemas" / "consumes"


def _declared() -> dict[str, dict]:
    return {
        path.stem: json.loads(path.read_text(encoding="utf-8"))
        for path in sorted(EMITS.glob("*.json"))
    }


@pytest.fixture
def emitted(monkeypatch):
    """Every (name, payload) handed to the action registry's emit validation."""
    from stapel_core.comm import action_registry

    seen: list[tuple[str, dict]] = []
    original = action_registry.validate

    def _record(name, payload):
        seen.append((name, json.loads(json.dumps(payload))))
        return original(name, payload)

    monkeypatch.setattr(action_registry, "validate", _record)
    return seen


def _walk_every_emit_path(client_for, user, guest, provider, bookables, settings):
    """The real paths that emit: booking + mock payment (account and guest),
    a provider move, a payment mismatch, a customer cancel."""
    from stapel_core.comm import emit, mutate_and_emit

    settings.STAPEL_RESERVATIONS = {
        **settings.STAPEL_RESERVATIONS, "PAYMENT": "mock", "BOOKING_REQUIRES_ACCOUNT": False,
    }
    day = weekday_ahead()
    for key in ("a", "g", "b", "c"):
        bookables.put(key, price="30.00")
    customer = client_for(user)
    paid = book(customer, "a", at(day, 10))
    assert paid.status_code == 201, paid.content
    guest_paid = book(client_for(guest), "g", at(day, 11))
    assert guest_paid.status_code == 201, guest_paid.content
    moved = client_for(provider).post(
        f"{V1}/provider/reservations/{paid.json()['id']}/transition/",
        {"to": "cancelled_by_provider", "reason": "sick"}, format="json",
    )
    assert moved.status_code == 200, moved.content

    settings.STAPEL_RESERVATIONS = {**settings.STAPEL_RESERVATIONS, "PAYMENT": "none"}
    short = book(customer, "b", at(day, 12)).json()
    with mutate_and_emit():
        emit("payment.completed", {
            "reference_type": "reservation", "reference_key": str(short["id"]),
            "amount": "1.00", "currency": "USD", "provider_ref": "short-1",
        })
    cancelled = book(customer, "c", at(day, 13)).json()
    assert dt.datetime.fromisoformat(cancelled["start"]) - dt.datetime.now(UTC) > dt.timedelta(days=1)
    assert customer.post(f"{V1}/reservations/{cancelled['id']}/cancel/").status_code == 200
    return paid.json(), guest_paid.json()


def test_every_emitted_fact_is_declared_and_matches_its_file(
    emitted, client_for, user, guest, provider, bookables, settings
):
    _walk_every_emit_path(client_for, user, guest, provider, bookables, settings)
    declared = _declared()
    ours = [(name, payload) for name, payload in emitted if name != "payment.completed"]
    foreign = sorted({name for name, _ in ours if name not in declared})
    assert foreign == [], f"reservations emitted facts it does not declare: {foreign}"
    for name, payload in ours:
        jsonschema.Draft202012Validator(declared[name]).validate(payload)
    assert sorted({name for name, _ in ours}) == sorted(declared), (
        "a declared fact no emit path here produces: add its path to the walk"
    )


def test_reservations_never_emits_the_payment_modules_fact(
    emitted, client_for, user, guest, provider, bookables, settings
):
    _walk_every_emit_path(client_for, user, guest, provider, bookables, settings)
    # The one payment.completed in the walk is the test's own stand-in for a
    # payment module; reservations' paths never produce one.
    assert [p["provider_ref"] for n, p in emitted if n == "payment.completed"] == ["short-1"]


def test_the_mock_payment_fact_is_simulated_and_null_for_a_guest(
    emitted, client_for, user, guest, provider, bookables, settings
):
    paid, guest_paid = _walk_every_emit_path(client_for, user, guest, provider, bookables, settings)
    facts = {p["reference_key"]: p for n, p in emitted if n == "reservations.payment.completed"}
    assert facts[str(paid["id"])]["user_id"] == str(user.pk)
    assert facts[str(paid["id"])]["simulated"] is True
    assert facts[str(guest_paid["id"])]["user_id"] is None
    assert Reservation.objects.get(pk=guest_paid["id"]).payment_status == "paid"


@pytest.mark.parametrize("path", sorted(CONSUMES.glob("*.json")), ids=lambda p: p.stem)
def test_no_consumer_side_schema_reaches_the_action_registry(path):
    """A consumed fact's schema is its owner's; reservations registers none."""
    from stapel_core.comm import action_registry

    assert path.stem not in action_registry._schemas, (
        f"a schema for {path.stem!r} is registered in a reservations-only process: "
        "a consumer passed schema= to on_action, which (before stapel-core 0.96) "
        "makes the copy the contract the owner's emits are validated against"
    )
