"""Versioned rates: the newest row of biz_rate_set is in force."""

from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.business.costing import Rates, RoundingRule
from backend.app.business.models import BizRateSet
from backend.app.business.money import quantize_unit, to_decimal

RATE_FIELDS = (
    "filament_eur_per_kg",
    "energy_eur_per_kwh",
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
    """The rates in force. The first call seeds them from upstream settings."""
    row = (await db.execute(select(BizRateSet).order_by(BizRateSet.id.desc()).limit(1))).scalar_one_or_none()
    if row is not None:
        return row
    values = dict(DEFAULTS)
    values["filament_eur_per_kg"] = await _upstream_default(
        db, "default_filament_cost", DEFAULTS["filament_eur_per_kg"]
    )
    values["energy_eur_per_kwh"] = await _upstream_default(db, "energy_cost_per_kwh", DEFAULTS["energy_eur_per_kwh"])
    row = BizRateSet(**values, rounding_rule=RoundingRule.END_90.value, cost_window=5, note="Initial rates")
    db.add(row)
    await db.flush()
    return row


async def update_rates(db: AsyncSession, changes: dict) -> BizRateSet:
    """Add a new version with ``changes`` applied over the current one."""
    current = await current_rate_set(db)
    values = {f: getattr(current, f) for f in RATE_FIELDS}
    values["rounding_rule"] = current.rounding_rule
    values["cost_window"] = current.cost_window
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
