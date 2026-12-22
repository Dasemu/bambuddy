"""API schemas of the business module. Amounts travel as strings ("12.50")."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, PlainSerializer

from backend.app.business.costing import RoundingRule
from backend.app.business.money import quantize_cents, quantize_unit, to_decimal
from backend.app.schemas.not_null import IgnoresNullForRequiredColumns


def _parse(value):
    return None if value is None or value == "" else quantize_unit(to_decimal(value))


# Accepts "12,5", "12.5" or 12.5 (kept to 4 decimals); sent as a string, never a float.
Amount = Annotated[
    Decimal, BeforeValidator(_parse), PlainSerializer(lambda v: format(v, "f"), return_type=str, when_used="json")
]
OptionalAmount = Annotated[
    Decimal | None,
    BeforeValidator(_parse),
    PlainSerializer(lambda v: None if v is None else format(v, "f"), return_type=str | None, when_used="json"),
]

# Prices and totals, always to the cent.
Cents = Annotated[
    Decimal,
    BeforeValidator(lambda v: quantize_cents(to_decimal(v))),
    PlainSerializer(lambda v: format(v, "f"), return_type=str, when_used="json"),
]
# Percentages, as computed (one decimal).
OptionalPct = Annotated[
    Decimal | None,
    PlainSerializer(lambda v: None if v is None else format(v, "f"), return_type=str | None, when_used="json"),
]


class RatesOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime | None
    filament_eur_per_kg: Amount
    energy_eur_per_kwh: Amount
    printer_power_kw: Amount
    machine_eur_per_hour: Amount
    labour_eur_per_hour: Amount
    price_multiplier: Amount
    rounding_rule: RoundingRule
    cost_window: int
    note: str | None


class RatesUpdate(IgnoresNullForRequiredColumns):
    __orm_table__ = "biz_rate_set"

    filament_eur_per_kg: OptionalAmount = None
    energy_eur_per_kwh: OptionalAmount = None
    printer_power_kw: OptionalAmount = None
    machine_eur_per_hour: OptionalAmount = None
    labour_eur_per_hour: OptionalAmount = None
    price_multiplier: OptionalAmount = None
    rounding_rule: RoundingRule | None = None
    cost_window: int | None = Field(default=None, ge=1, le=100)
    note: str | None = Field(default=None, max_length=255)


class SpoolPriceOut(BaseModel):
    spool_id: int
    material: str | None
    color_name: str | None
    brand: str | None
    label_weight: int
    archived: bool
    roll_price: OptionalAmount
    roll_grams: int | None
    eur_per_kg: OptionalAmount  # what prints will use
    source: str  # "roll_price", "upstream" or "default"


class SpoolPriceIn(IgnoresNullForRequiredColumns):
    __orm_table__ = "biz_spool_price"

    roll_price: Amount = Field(ge=0)
    roll_grams: int | None = Field(default=None, gt=0, le=100_000)  # default: the spool's label weight


class FilamentIn(BaseModel):
    grams: Amount = Field(ge=0)
    material: str | None = Field(default=None, max_length=50)
    color: str | None = Field(default=None, max_length=50)
    spool_id: int | None = None
    eur_per_kg: OptionalAmount = Field(default=None, ge=0)


class FilamentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    material: str | None
    color: str | None
    spool_ref: int | None
    grams: Amount
    eur_per_kg: Amount
    cost: Amount


class ManualPrintIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    status: str = Field(pattern="^(completed|failed|cancelled)$")
    started_at: datetime
    duration_minutes: int = Field(ge=0, le=60 * 24 * 14)
    filaments: list[FilamentIn] = Field(min_length=1, max_length=16)
    energy_kwh: OptionalAmount = Field(default=None, ge=0)
    notes: str | None = None


class PrintUpdate(IgnoresNullForRequiredColumns):
    __orm_table__ = "biz_print"

    notes: str | None = None
    name: str | None = Field(default=None, min_length=1, max_length=255)


class AllocationIn(BaseModel):
    product_id: int
    good: int = Field(ge=0, le=10_000)
    rejected: int = Field(default=0, ge=0, le=10_000)
    grams_override: OptionalAmount = Field(default=None, ge=0)


class AllocationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    product_id: int
    product_name: str
    good: int
    rejected: int
    grams_override: OptionalAmount
    grams: Amount
    cost_share: Amount
    unit_cost: OptionalAmount


class PrintOut(BaseModel):
    id: int
    source: str
    print_log_entry_id: int | None
    name: str
    status: str
    is_expense: bool
    started_at: datetime
    duration_seconds: int
    total_grams: Amount
    energy_kwh: Amount
    energy_measured: bool
    filament_cost: Amount
    energy_cost: Amount
    machine_cost: Amount
    total_cost: Amount
    rate_set_id: int
    has_thumbnail: bool
    notes: str | None
    filaments: list[FilamentOut]
    allocations: list[AllocationOut]
    unallocated: bool


class ImportResult(BaseModel):
    imported: int
    prints: list[PrintOut]


class ExtraIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    unit_cost: Amount = Field(ge=0)


class ExtraOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str
    unit_cost: Amount


class ProductIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    sku: str | None = Field(default=None, max_length=64)
    description: str | None = None
    reference_grams: OptionalAmount = Field(default=None, ge=0)
    labour_minutes: Amount = Field(default=Decimal(0), ge=0)
    multiplier: OptionalAmount = Field(default=None, gt=0)
    rounding_rule: RoundingRule | None = None
    manual_price: OptionalAmount = Field(default=None, ge=0)
    active: bool = True
    extras: list[ExtraIn] = Field(default_factory=list, max_length=20)


class ProductUpdate(IgnoresNullForRequiredColumns):
    """Only the fields sent change. Send null to clear an optional value."""

    __orm_table__ = "biz_product"

    name: str | None = Field(default=None, min_length=1, max_length=200)
    sku: str | None = Field(default=None, max_length=64)
    description: str | None = None
    reference_grams: OptionalAmount = Field(default=None, ge=0)
    labour_minutes: OptionalAmount = Field(default=None, ge=0)
    multiplier: OptionalAmount = Field(default=None, gt=0)
    rounding_rule: RoundingRule | None = None
    manual_price: OptionalAmount = Field(default=None, ge=0)
    active: bool | None = None
    extras: list[ExtraIn] | None = Field(default=None, max_length=20)


class PriceOut(BaseModel):
    suggested: Cents
    price: Cents
    margin: Cents
    margin_pct: OptionalPct
    is_override: bool


class ProductCostOut(BaseModel):
    batches: int
    good_pieces: int
    rejected_pieces: int
    production_per_piece: OptionalAmount
    labour_per_piece: Amount
    extras_per_piece: Amount
    cost_per_piece: OptionalAmount
    multiplier: Amount
    rounding_rule: RoundingRule
    price: PriceOut | None


class ProductOut(BaseModel):
    id: int
    name: str
    sku: str | None
    description: str | None
    has_photo: bool
    reference_grams: OptionalAmount
    labour_minutes: Amount
    multiplier: OptionalAmount
    rounding_rule: RoundingRule | None
    manual_price: OptionalAmount
    active: bool
    extras: list[ExtraOut]
    cost: ProductCostOut


class ProductHistoryItem(BaseModel):
    print_id: int
    print_name: str
    started_at: datetime
    good: int
    rejected: int
    cost_share: Amount
    unit_cost: OptionalAmount


class ProductDetailOut(ProductOut):
    history: list[ProductHistoryItem]


class QuoteIn(BaseModel):
    grams_per_plate: Amount = Field(gt=0)
    eur_per_kg: OptionalAmount = Field(default=None, ge=0)
    print_minutes_per_plate: Amount = Field(ge=0)
    pieces_per_plate: int = Field(ge=1, le=10_000)
    quantity: int = Field(ge=1, le=100_000)
    labour_minutes_per_piece: Amount = Field(default=Decimal(0), ge=0)
    extras_per_piece: Amount = Field(default=Decimal(0), ge=0)
    multiplier: OptionalAmount = Field(default=None, gt=0)
    rounding_rule: RoundingRule | None = None


class QuoteOut(BaseModel):
    rate_set_id: int
    plates: int
    plate_filament: Amount
    plate_energy: Amount
    plate_machine: Amount
    plate_total: Amount
    unit_cost: Amount
    unit_price: PriceOut
    total_cost: Cents
    total_price: Cents
