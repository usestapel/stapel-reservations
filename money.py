"""Money rules of stapel-reservations: Decimal inside, strings on the wire.

A reservation carries one price (the bookable's price per reservation, as
the resolver answered it at booking time) or none (a free reservation).
"""
from __future__ import annotations

import logging
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

logger = logging.getLogger(__name__)

#: Decimal places of every money column (currencies with exponent 2 only).
DECIMAL_PLACES = 2
QUANTUM = Decimal("0.01")

#: Column width (max_digits) — models.py reads this, never a literal.
AMOUNT_MAX_DIGITS = 12
AMOUNT_INTEGER_DIGITS = AMOUNT_MAX_DIGITS - DECIMAL_PLACES

#: Strict upper bound of a price the resolver may answer.
AMOUNT_LIMIT = Decimal(10) ** AMOUNT_INTEGER_DIGITS


class MalformedPrice(ValueError):
    """A price that is not a non-negative 2-dp decimal below the column."""


def parse_price(raw) -> Decimal | None:
    """A resolver's price string as a Decimal, ``None`` for a free bookable.

    Floats are refused: a float price is already a rounding error.
    """
    if raw is None:
        return None
    if isinstance(raw, float) or isinstance(raw, bool):
        raise MalformedPrice(f"price must be a decimal string, got {raw!r}")
    try:
        value = Decimal(str(raw))
    except (InvalidOperation, TypeError, ValueError):
        raise MalformedPrice(f"price is not a decimal: {raw!r}") from None
    if not value.is_finite() or value < 0:
        raise MalformedPrice(f"price must be finite and non-negative: {raw!r}")
    if value != value.quantize(QUANTUM):
        raise MalformedPrice(f"price has more than {DECIMAL_PLACES} decimal places: {raw!r}")
    if value >= AMOUNT_LIMIT:
        raise MalformedPrice(f"price {raw!r} does not fit the amount column")
    return value.quantize(QUANTUM)


def to_wire(value: Decimal | None) -> str | None:
    return None if value is None else str(value.quantize(QUANTUM))


def currencies_converter(amount: Decimal, currency: str, base: str) -> Decimal | None:
    """Default ``AMOUNT_BASE_CONVERTER``: ask ``currencies.convert`` by name.

    Same currency is the identity. No provider, or a failing one, answers
    ``None`` — an unknown base amount beats a wrong one.
    """
    if not currency or currency == base:
        return amount
    from stapel_core.comm import CommError, call, function_unreachable_reason

    if function_unreachable_reason("currencies.convert"):
        return None
    try:
        reply = call(
            "currencies.convert",
            {"amount": str(amount), "from_currency": currency, "to_currency": base},
        )
        return Decimal(str(reply["amount"])).quantize(QUANTUM, rounding=ROUND_HALF_UP)
    except (CommError, KeyError, TypeError, InvalidOperation):
        logger.warning(
            "reservations: base amount conversion %s %s -> %s failed; storing NULL",
            amount, currency, base, exc_info=True,
        )
        return None
