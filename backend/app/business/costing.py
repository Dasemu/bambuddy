"""Pure cost and price calculations. No database access.

All inputs and outputs are ``Decimal``. Intermediate values keep the stored
precision (0.0001 EUR); prices are fixed to cents by the rounding rules.
"""

from dataclasses import dataclass
from decimal import ROUND_CEILING, Decimal
from enum import StrEnum

from backend.app.business.money import CENT, UNIT, ZERO, quantize_cents, quantize_unit

GRAMS_PER_KG = Decimal(1000)
SECONDS_PER_HOUR = Decimal(3600)
MINUTES_PER_HOUR = Decimal(60)


class RoundingRule(StrEnum):
    NONE = "none"  # nearest cent
    UP_0_50 = "up_0_50"  # next 0.50
    UP_1 = "up_1"  # next whole euro
    END_90 = "end_90"  # next price ending in .90
    END_95 = "end_95"  # next price ending in .95


@dataclass(frozen=True)
class Rates:
    """The rates a calculation uses (one row of biz_rate_set)."""

    filament_eur_per_kg: Decimal  # when the spool has no price
    energy_eur_per_kwh: Decimal
    printer_power_kw: Decimal  # when no smart plug measured the print
    machine_eur_per_hour: Decimal  # wear and depreciation
    labour_eur_per_hour: Decimal
    price_multiplier: Decimal
    rounding_rule: RoundingRule


@dataclass(frozen=True)
class FilamentUse:
    grams: Decimal
    eur_per_kg: Decimal


@dataclass(frozen=True)
class PlateCost:
    filament: Decimal
    energy: Decimal
    machine: Decimal

    @property
    def total(self) -> Decimal:
        return self.filament + self.energy + self.machine


def filament_cost(uses: list[FilamentUse]) -> Decimal:
    return quantize_unit(sum((u.grams / GRAMS_PER_KG * u.eur_per_kg for u in uses), ZERO))


def energy_kwh(duration_seconds: int, measured_kwh: Decimal | None, rates: Rates) -> Decimal:
    """Measured kWh when a smart plug recorded it, else power x time."""
    if measured_kwh is not None:
        return measured_kwh
    return Decimal(duration_seconds) / SECONDS_PER_HOUR * rates.printer_power_kw


def plate_cost(uses: list[FilamentUse], duration_seconds: int, measured_kwh: Decimal | None, rates: Rates) -> PlateCost:
    """Cost of one print (plate): filament + electricity + machine wear."""
    if duration_seconds < 0:
        raise ValueError("duration cannot be negative")
    kwh = energy_kwh(duration_seconds, measured_kwh, rates)
    return PlateCost(
        filament=filament_cost(uses),
        energy=quantize_unit(kwh * rates.energy_eur_per_kwh),
        machine=quantize_unit(Decimal(duration_seconds) / SECONDS_PER_HOUR * rates.machine_eur_per_hour),
    )


def split_amount(total: Decimal, weights: list[Decimal]) -> list[Decimal]:
    """Split ``total`` in proportion to ``weights``, exactly.

    Each share is rounded to 0.0001; the rounding remainder goes to the
    largest shares so that the shares always add up to ``total``. With all
    weights zero, the total is split evenly.
    """
    if not weights:
        return []
    if any(w < 0 for w in weights):
        raise ValueError("weights cannot be negative")
    total = quantize_unit(total)
    weight_sum = sum(weights, ZERO)
    if weight_sum == 0:
        weights = [Decimal(1)] * len(weights)
        weight_sum = Decimal(len(weights))
    shares = [quantize_unit(total * w / weight_sum) for w in weights]
    remainder = total - sum(shares, ZERO)
    steps = int(remainder / UNIT)
    order = sorted(range(len(weights)), key=lambda i: (-weights[i], i))
    step = UNIT if steps > 0 else -UNIT
    for k in range(abs(steps)):
        shares[order[k % len(order)]] += step
    return shares


@dataclass(frozen=True)
class AllocationInput:
    """One product on a plate."""

    good: int
    rejected: int
    reference_grams_per_piece: Decimal | None
    grams_override: Decimal | None = None


def allocation_weights(items: list[AllocationInput]) -> list[Decimal]:
    """Grams each product used on the plate.

    An edited value wins. Otherwise pieces (good + rejected) x the product's
    reference grams. A product without reference grams counts its pieces
    only, as if every piece weighed the same.
    """
    have_reference = all(i.grams_override is not None or i.reference_grams_per_piece for i in items)
    weights = []
    for item in items:
        pieces = Decimal(item.good + item.rejected)
        if item.grams_override is not None:
            weights.append(item.grams_override)
        elif have_reference and item.reference_grams_per_piece:
            weights.append(pieces * item.reference_grams_per_piece)
        else:
            weights.append(pieces)
    return weights


def unit_production_cost(plate_share: Decimal, good: int) -> Decimal | None:
    """Plate cost per good piece; rejected pieces make the good ones dearer."""
    if good <= 0:
        return None
    return quantize_unit(plate_share / good)


def labour_cost(minutes_per_piece: Decimal, rates: Rates) -> Decimal:
    return quantize_unit(minutes_per_piece / MINUTES_PER_HOUR * rates.labour_eur_per_hour)


def piece_cost(production: Decimal, minutes_per_piece: Decimal, extras_per_piece: Decimal, rates: Rates) -> Decimal:
    """Full cost of one good piece."""
    return quantize_unit(production + labour_cost(minutes_per_piece, rates) + extras_per_piece)


def apply_rounding(amount: Decimal, rule: RoundingRule) -> Decimal:
    """Round a suggested price up according to the rule."""
    if amount < 0:
        raise ValueError("price cannot be negative")
    if rule == RoundingRule.NONE:
        return quantize_cents(amount)
    if rule == RoundingRule.UP_0_50:
        step = Decimal("0.50")
        return ((amount / step).to_integral_value(rounding=ROUND_CEILING) * step).quantize(CENT)
    if rule == RoundingRule.UP_1:
        return amount.to_integral_value(rounding=ROUND_CEILING).quantize(CENT)
    ending = Decimal("0.90") if rule == RoundingRule.END_90 else Decimal("0.95")
    candidate = (amount - ending).to_integral_value(rounding=ROUND_CEILING) + ending
    return candidate.quantize(CENT)


@dataclass(frozen=True)
class PriceResult:
    cost: Decimal
    suggested: Decimal  # cost x multiplier, rounded
    price: Decimal  # manual override when set, else suggested
    margin: Decimal  # price - cost
    margin_pct: Decimal | None  # margin / price x 100, one decimal

    @property
    def is_override(self) -> bool:
        return self.price != self.suggested


def price_for(
    cost: Decimal,
    multiplier: Decimal,
    rule: RoundingRule,
    manual_price: Decimal | None = None,
) -> PriceResult:
    if multiplier <= 0:
        raise ValueError("multiplier must be positive")
    suggested = apply_rounding(cost * multiplier, rule)
    price = quantize_cents(manual_price) if manual_price is not None else suggested
    margin = quantize_cents(price - cost)
    margin_pct = None if price == 0 else ((price - cost) / price * 100).quantize(Decimal("0.1"))
    return PriceResult(cost=quantize_unit(cost), suggested=suggested, price=price, margin=margin, margin_pct=margin_pct)


@dataclass(frozen=True)
class QuoteInput:
    grams_per_plate: Decimal
    eur_per_kg: Decimal | None  # None: the rate's default filament price
    print_seconds_per_plate: int
    pieces_per_plate: int
    quantity: int
    labour_minutes_per_piece: Decimal
    extras_per_piece: Decimal
    multiplier: Decimal | None = None
    rounding_rule: RoundingRule | None = None


@dataclass(frozen=True)
class QuoteResult:
    plates: int
    plate: PlateCost
    unit_cost: Decimal
    unit_price: PriceResult
    total_cost: Decimal
    total_price: Decimal


def quote(q: QuoteInput, rates: Rates) -> QuoteResult:
    """Estimate from slicer numbers, before printing. Same formulas as real prints."""
    if q.pieces_per_plate <= 0 or q.quantity <= 0:
        raise ValueError("pieces per plate and quantity must be positive")
    plates = -(-q.quantity // q.pieces_per_plate)  # ceil
    kg_price = q.eur_per_kg if q.eur_per_kg is not None else rates.filament_eur_per_kg
    plate = plate_cost([FilamentUse(q.grams_per_plate, kg_price)], q.print_seconds_per_plate, None, rates)
    production = quantize_unit(plate.total / q.pieces_per_plate)
    unit = piece_cost(production, q.labour_minutes_per_piece, q.extras_per_piece, rates)
    priced = price_for(unit, q.multiplier or rates.price_multiplier, q.rounding_rule or rates.rounding_rule)
    return QuoteResult(
        plates=plates,
        plate=plate,
        unit_cost=unit,
        unit_price=priced,
        total_cost=quantize_cents(unit * q.quantity),
        total_price=quantize_cents(priced.price * q.quantity),
    )


@dataclass(frozen=True)
class SaleAmounts:
    revenue: Decimal  # quantity x unit price, to the cent
    cost: Decimal | None  # quantity x frozen unit cost; None when the product had no cost yet
    fee: Decimal  # channel fee: revenue x pct / 100 + fixed per sale, to the cent
    profit: Decimal | None  # revenue - fee - cost, to the cent
    margin_pct: Decimal | None  # profit / revenue x 100, one decimal


def sale_amounts(
    quantity: int,
    unit_price: Decimal,
    unit_cost: Decimal | None,
    fee_pct: Decimal = ZERO,
    fee_fixed: Decimal = ZERO,
) -> SaleAmounts:
    """Amounts of one sale line. Physical sales have no fee (both rates zero)."""
    if quantity <= 0:
        raise ValueError("quantity must be positive")
    if unit_price < 0 or fee_pct < 0 or fee_fixed < 0 or (unit_cost is not None and unit_cost < 0):
        raise ValueError("amounts cannot be negative")
    revenue = quantize_cents(unit_price * quantity)
    fee = quantize_cents(revenue * fee_pct / 100 + fee_fixed)
    cost = quantize_unit(unit_cost * quantity) if unit_cost is not None else None
    profit = quantize_cents(revenue - fee - cost) if cost is not None else None
    margin_pct = None if profit is None or revenue == 0 else (profit / revenue * 100).quantize(Decimal("0.1"))
    return SaleAmounts(revenue=revenue, cost=cost, fee=fee, profit=profit, margin_pct=margin_pct)
