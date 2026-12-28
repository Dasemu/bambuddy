"""API schemas of the business module. Amounts travel as strings ("12.50")."""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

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
    price_multiplier: Amount
    rounding_rule: RoundingRule
    cost_window: int
    note: str | None


class RatesUpdate(IgnoresNullForRequiredColumns):
    __orm_table__ = "biz_rate_set"
    # Refuse, not ignore, the prices that belong to Bambuddy's settings.
    model_config = ConfigDict(extra="forbid")

    price_multiplier: OptionalAmount = None
    rounding_rule: RoundingRule | None = None
    cost_window: int | None = Field(default=None, ge=1, le=100)
    note: str | None = Field(default=None, max_length=255)


class SpoolOut(BaseModel):
    spool_id: int
    material: str | None
    color_name: str | None
    brand: str | None
    eur_per_kg: Amount  # what prints will use
    is_default_price: bool  # the spool has no price of its own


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
    personal_grams: Amount
    personal_cost: Amount


class ImportResult(BaseModel):
    imported: int
    prints: list[PrintOut]


class SettlingPrintOut(BaseModel):
    """A print that just ended: copied, with its cost, at ``ready_at``."""

    print_log_entry_id: int
    name: str
    status: str
    started_at: datetime
    duration_seconds: int
    total_grams: Amount
    ready_at: datetime


class SyncResult(BaseModel):
    imported: int
    settling: list[SettlingPrintOut]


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
    multiplier: OptionalAmount
    rounding_rule: RoundingRule | None
    manual_price: OptionalAmount
    active: bool
    extras: list[ExtraOut]
    cost: ProductCostOut
    stock: int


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
    extras_per_piece: Amount = Field(default=Decimal(0), ge=0)
    multiplier: OptionalAmount = Field(default=None, gt=0)
    rounding_rule: RoundingRule | None = None


class QuoteOut(BaseModel):
    rate_set_id: int
    plates: int
    plate_filament: Amount
    plate_energy: Amount
    plate_machine: Amount = Decimal(0)  # only in quotes saved when Tarifas had a wear rate
    plate_total: Amount
    unit_cost: Amount
    unit_price: PriceOut
    total_cost: Cents
    total_price: Cents


class ChannelIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    fee_pct: Amount = Field(default=Decimal(0), ge=0, le=100)
    fee_fixed: Amount = Field(default=Decimal(0), ge=0)
    active: bool = True


class ChannelUpdate(IgnoresNullForRequiredColumns):
    __orm_table__ = "biz_channel"

    name: str | None = Field(default=None, min_length=1, max_length=100)
    fee_pct: OptionalAmount = Field(default=None, ge=0, le=100)
    fee_fixed: OptionalAmount = Field(default=None, ge=0)
    active: bool | None = None


class ChannelOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    fee_pct: Amount
    fee_fixed: Amount
    active: bool


class SaleIn(BaseModel):
    product_id: int
    quantity: int = Field(ge=1, le=100_000)
    sold_at: datetime
    channel_id: int | None = None  # None: the default channel
    unit_price: OptionalAmount = Field(default=None, ge=0)  # None: the product's current price
    notes: str | None = None


class SaleOut(BaseModel):
    id: int
    product_id: int
    product_name: str
    channel_id: int
    channel_name: str
    sold_at: datetime
    quantity: int
    unit_price: Amount
    unit_cost: OptionalAmount
    revenue: Cents
    cost: OptionalAmount
    fee: Cents
    profit: OptionalAmount
    margin_pct: OptionalPct
    rate_set_id: int
    notes: str | None


# Spools are not entered here: they come from the inventory.
ExpenseCategory = Literal["part", "tool", "supplies", "other"]


class ExpenseIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    amount: Amount = Field(gt=0)
    spent_on: date
    category: ExpenseCategory = "other"
    shop: str | None = Field(default=None, max_length=200)
    notes: str | None = None


class ExpenseUpdate(IgnoresNullForRequiredColumns):
    """Only the fields sent change. A spool's expense takes only spent_on and notes."""

    __orm_table__ = "biz_expense"
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=200)
    amount: OptionalAmount = Field(default=None, gt=0)
    spent_on: date | None = None
    category: ExpenseCategory | None = None
    shop: str | None = Field(default=None, max_length=200)
    notes: str | None = None


class ExpenseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    amount: Cents
    spent_on: date
    category: str
    shop: str | None
    spool_ref: int | None  # set: price, name and shop are changed in the inventory
    notes: str | None


class AdjustmentIn(BaseModel):
    product_id: int
    quantity: int = Field(ge=-100_000, le=100_000)  # signed: + found, - lost or given away
    occurred_at: datetime | None = None
    notes: str | None = Field(default=None, max_length=500)


class MovementOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    product_id: int
    kind: str
    quantity: int
    occurred_at: datetime
    print_id: int | None
    sale_id: int | None
    notes: str | None


class StockOut(BaseModel):
    product_id: int
    product_name: str
    sku: str | None
    active: bool
    produced: int
    sold: int
    adjusted: int
    on_hand: int
    unit_cost: OptionalAmount
    value: OptionalAmount  # on_hand x unit cost, when both are known and stock is positive


class SavedQuoteIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    input: QuoteIn
    notes: str | None = None


class SavedQuoteOut(BaseModel):
    id: int
    name: str
    created_at: datetime | None
    input: QuoteIn
    result: QuoteOut
    notes: str | None


class MonthOut(BaseModel):
    month: str
    prints: int
    failed_prints: int
    failure_rate: OptionalPct
    filament_grams: Amount
    failed_grams: Amount
    personal_grams: Amount
    personal_cost: Cents
    production_cost: Cents
    failure_expense: Cents
    purchases: Cents
    pieces_good: int
    pieces_rejected: int
    units_sold: int
    revenue: Cents
    fees: Cents
    cost_of_sales: Cents
    gross_profit: Cents
    net_profit: Cents


class TopProductOut(BaseModel):
    product_id: int
    name: str
    units_sold: int
    revenue: Cents
    profit: Cents
    pieces_good: int


class DashboardOut(BaseModel):
    first: str
    last: str
    timezone: str
    months: list[MonthOut]
    totals: MonthOut
    top_products: list[TopProductOut]


class ApiKeyAccessIn(IgnoresNullForRequiredColumns):
    """can_manage includes can_read."""

    __orm_table__ = "biz_api_key_access"

    can_read: bool = False
    can_manage: bool = False


class ApiKeyAccessOut(BaseModel):
    api_key_id: int
    can_read: bool
    can_manage: bool
