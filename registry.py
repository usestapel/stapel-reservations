"""Bookable-type registry and the keyed-batch resolver client.

The module ships knowing **no** bookable types. A host (or the booking
composite's preset) registers each type with the comm Function that
resolves it::

    STAPEL_RESERVATIONS = {"BOOKABLE_TYPES": {
        "listing": {"resolve": "listings.purchasables"},
        "room":    {"resolve": "hotel.bookables"},
    }}

or at runtime from an ``AppConfig.ready()`` with :func:`register_bookable_type`.
Built-ins <- settings <- runtime, ``None`` removes a type.

The resolver contract (``schemas/functions/bookables.json``) is the
``listings.purchasables`` contract, so a listing is bookable with no change
to listings::

    {"keys": [str, ...]}  ->  {key: {"title", "price", "currency",
        "available", "max_quantity", "seller_id", "image", "url"}}

An absent key is unknown. ``price`` is the price of one reservation;
``null`` is a free reservation. ``max_quantity`` is ignored (capacity lives
on the schedule). ``seller_id`` is the provider. Reservations asks the
resolver when a reservation is booked and when a provider saves a schedule;
reading slots, schedules or reservations never calls it.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Optional

from . import money

logger = logging.getLogger(__name__)

#: Built-ins are EMPTY — the module books nothing until a host says what.
BUILTIN_BOOKABLE_TYPES: dict[str, Optional[dict]] = {}

_runtime_types: dict[str, Optional[dict]] = {}

_SCHEMA_PATH = Path(__file__).resolve().parent / "schemas" / "functions" / "bookables.json"
_schema_cache: dict | None = None


class UnknownBookableType(Exception):
    """The type is not registered here."""


class ResolverUnavailable(Exception):
    """The resolver cannot be reached or answered something unusable.

    Never turned into a guess: the caller answers 503.
    """


@dataclass(frozen=True)
class Resolved:
    """One resolver answer, parsed and validated."""

    title: str
    price: Optional[Decimal]
    currency: str
    available: bool
    seller_id: str
    image: str
    url: str


def register_bookable_type(name: str, entry: Optional[dict]) -> None:
    """Register/override a bookable type at runtime (``None`` removes it)."""
    _runtime_types[name] = entry


def reset_bookable_types() -> None:
    """Tests only: drop runtime registrations."""
    _runtime_types.clear()


def get_bookable_types() -> dict[str, dict]:
    """Effective registry: built-ins <- settings <- runtime, live entries only."""
    from .conf import reservations_settings

    merged: dict[str, Optional[dict]] = dict(BUILTIN_BOOKABLE_TYPES)
    configured = reservations_settings.BOOKABLE_TYPES or {}
    if isinstance(configured, dict):
        merged.update(configured)
    merged.update(_runtime_types)
    return {name: entry for name, entry in merged.items() if entry is not None}


def is_registered(bookable_type: str) -> bool:
    entry = get_bookable_types().get(bookable_type)
    return isinstance(entry, dict) and bool(entry.get("resolve"))


def resolver_name(bookable_type: str) -> str:
    entry = get_bookable_types().get(bookable_type)
    if not isinstance(entry, dict) or not entry.get("resolve"):
        raise UnknownBookableType(bookable_type)
    return str(entry["resolve"])


def _result_schema() -> dict:
    global _schema_cache
    if _schema_cache is None:
        full = json.loads(_SCHEMA_PATH.read_text(encoding="utf-8"))
        _schema_cache = {"$defs": full["$defs"], "$ref": "#/$defs/result"}
    return _schema_cache


def _validate_reply(name: str, reply) -> None:
    from stapel_core.comm.config import validation_enabled

    if not validation_enabled():
        return
    import jsonschema

    try:
        jsonschema.validate(reply, _result_schema())
    except jsonschema.ValidationError as exc:
        raise ResolverUnavailable(
            f"resolver {name} answered outside the bookables contract: {exc.message}"
        ) from exc


def _parse(name: str, key: str, raw) -> Resolved:
    if not isinstance(raw, dict):
        raise ResolverUnavailable(f"resolver {name} answered a non-object for {key!r}")
    try:
        price = money.parse_price(raw.get("price"))
    except money.MalformedPrice as exc:
        raise ResolverUnavailable(f"resolver {name}, key {key!r}: {exc}") from exc
    currency = raw.get("currency")
    if price is None:
        currency = currency if isinstance(currency, str) and len(currency) == 3 else ""
    elif not isinstance(currency, str) or len(currency) != 3:
        raise ResolverUnavailable(f"resolver {name}, key {key!r}: bad currency {currency!r}")
    return Resolved(
        title=str(raw.get("title") or "")[:255],
        price=price,
        currency=currency.upper(),
        available=bool(raw.get("available")),
        seller_id=str(raw.get("seller_id") or "")[:64],
        image=str(raw.get("image") or "")[:500],
        url=str(raw.get("url") or "")[:500],
    )


def resolve(bookable_type: str, keys) -> dict[str, Resolved]:
    """Resolve *keys* of one type in one call. Absent keys are unknown.

    Raises :class:`UnknownBookableType` or :class:`ResolverUnavailable`.
    """
    from stapel_core.comm import CommError, call, function_unreachable_reason

    name = resolver_name(bookable_type)
    unique_keys = list(dict.fromkeys(str(k) for k in keys))
    if not unique_keys:
        return {}
    reason = function_unreachable_reason(name)
    if reason:
        raise ResolverUnavailable(f"resolver {name} for {bookable_type!r}: {reason}")
    try:
        reply = call(name, {"keys": unique_keys})
    except CommError as exc:
        raise ResolverUnavailable(f"resolver {name} failed: {exc}") from exc
    if not isinstance(reply, dict):
        raise ResolverUnavailable(f"resolver {name} answered {type(reply).__name__}, not an object")
    _validate_reply(name, reply)
    wanted = set(unique_keys)
    return {key: _parse(name, key, raw) for key, raw in reply.items() if key in wanted}


def resolve_one(bookable_type: str, key: str) -> Resolved | None:
    """One bookable, or ``None`` when the resolver does not know the key."""
    return resolve(bookable_type, [key]).get(str(key))
