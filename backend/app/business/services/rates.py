"""Versioned rates: the newest row of biz_rate_set is in force.

The default filament price and the electricity price belong to upstream's
settings (Settings > Cost tracking). The module never edits them: a change
there adds a new version here the next time the rates are read.
"""

from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.business.costing import Rates, RoundingRule
from backend.app.business.models import BizRateSet
from backend.app.business.money import quantize_unit, to_decimal

# Our field -> the upstream setting that holds it.
UPSTREAM_FIELDS = {"filament_eur_per_kg": "default_filament_cost", "energy_eur_per_kwh": "energy_cost_per_kwh"}

# Rates edited in the module.
RATE_FIELDS = (
    "printer_power_kw",
    "machine_eur_per_hour",
    "labour_eur_per_hour",
    "price_multiplier",
)

DEFAULTS = {
    "filament_eur_per_kg": Decimal("25"),
    "energy_eur_per_kwh": Decimal("0.15"),
    "printer_power_kw": Decimal("0.12"),  # Bambu Lab P1S average while printing PLA
    "machine_eur_per_hour": Decimal("0.30"),
    "labour_eur_per_hour": Decimal("15"),
    "price_multiplier": Decimal("2.5"),
}


async def _upstream_default(db: AsyncSession, key: str, fallback: Decimal) -> Decimal:
    from backend.app.api.routes.settings import get_setting

    raw = await get_setting(db, key)
    try:
        value = to_decimal(raw) if raw not in (None, "") else fallback
    except (TypeError, ValueError):
        return fallback
    return quantize_unit(value) if value >= 0 else fallback


async def current_rate_set(db: AsyncSession) -> BizRateSet:
    """The rates in force, with upstream's current filament and electricity prices.

    Adds a version when there is none yet, or when a price changed upstream.
    """
    row = (await db.execute(select(BizRateSet).order_by(BizRateSet.id.desc()).limit(1))).scalar_one_or_none()
    upstream = {field: await _upstream_default(db, key, DEFAULTS[field]) for field, key in UPSTREAM_FIELDS.items()}
    if row is None:
        row = BizRateSet(
            **{**DEFAULTS, **upstream},
            rounding_rule=RoundingRule.END_90.value,
            cost_window=5,
            note="Tarifas iniciales",
        )
    elif any(getattr(row, field) != value for field, value in upstream.items()):
        row = BizRateSet(**{**_values(row), **upstream}, note="Cambio de precios en los ajustes de Bambuddy")
    else:
        return row
    db.add(row)
    await db.flush()
    return row


def _values(row: BizRateSet) -> dict:
    return {f: getattr(row, f) for f in (*UPSTREAM_FIELDS, *RATE_FIELDS, "rounding_rule", "cost_window")}


async def update_rates(db: AsyncSession, changes: dict) -> BizRateSet:
    """Add a new version with ``changes`` applied over the current one."""
    current = await current_rate_set(db)
    values = _values(current)
    for key, value in changes.items():
        if value is None or key == "note":
            continue
        if key in RATE_FIELDS:
            amount = quantize_unit(to_decimal(value))
            if amount < 0 or (key == "price_multiplier" and amount <= 0):
                raise ValueError(f"{key} must be positive")
            values[key] = amount
        elif key == "rounding_rule":
            values[key] = RoundingRule(value).value
        elif key == "cost_window":
            if int(value) < 1:
                raise ValueError("cost_window must be at least 1")
            values[key] = int(value)
        else:
            raise ValueError(f"unknown rate: {key}")
    row = BizRateSet(**values, note=changes.get("note"))
    db.add(row)
    await db.flush()
    return row


def to_rates(row: BizRateSet) -> Rates:
    return Rates(
        filament_eur_per_kg=row.filament_eur_per_kg,
        energy_eur_per_kwh=row.energy_eur_per_kwh,
        printer_power_kw=row.printer_power_kw,
        machine_eur_per_hour=row.machine_eur_per_hour,
        labour_eur_per_hour=row.labour_eur_per_hour,
        price_multiplier=row.price_multiplier,
        rounding_rule=RoundingRule(row.rounding_rule),
    )
