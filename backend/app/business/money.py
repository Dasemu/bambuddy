"""Exact money handling for the business module.

Amounts are Python ``Decimal`` everywhere. In the database they are stored as
integers counting 1/10,000 of a euro (``Money`` column type), which behaves
the same on SQLite (no real decimal type) and PostgreSQL. Cents are only
applied when a value is shown or a price is fixed.
"""

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from sqlalchemy import BigInteger
from sqlalchemy.types import TypeDecorator

SCALE = 10_000  # stored units per euro
UNIT = Decimal("0.0001")
CENT = Decimal("0.01")
ZERO = Decimal("0")


def to_decimal(value: object) -> Decimal:
    """A Decimal from user or upstream input. Floats go through ``str``.

    Upstream stores floats (``0.1`` is not exact); ``str(0.1)`` is ``"0.1"``,
    which is what the user typed, so that is the value we keep.
    """
    if isinstance(value, Decimal):
        result = value
    elif isinstance(value, bool):
        raise TypeError("booleans are not amounts")
    elif isinstance(value, int | float | str):
        try:
            result = Decimal(str(value).strip().replace(",", "."))
        except InvalidOperation as exc:
            raise ValueError(f"not a number: {value!r}") from exc
    else:
        raise TypeError(f"cannot read {type(value).__name__} as an amount")
    if not result.is_finite():
        raise ValueError(f"not a finite number: {value!r}")
    return result


def quantize_unit(value: Decimal) -> Decimal:
    """Round to the stored precision (0.0001)."""
    return value.quantize(UNIT, rounding=ROUND_HALF_UP)


def quantize_cents(value: Decimal) -> Decimal:
    """Round half up to cents, for display and fixed prices."""
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


class Money(TypeDecorator):
    """Decimal euros stored as an integer number of 1/10,000 euro."""

    impl = BigInteger
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        return int(quantize_unit(to_decimal(value)) * SCALE)

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        return (Decimal(int(value)) / SCALE).quantize(UNIT)
