"""Tables of the business module. All names start with ``biz_``.

Upstream rows are referenced by plain integer ids (no foreign keys), so the
module never constrains or alters upstream tables. Money and quantities use
the ``Money`` column type (exact Decimal, 4 decimal places).
"""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    false,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.business.money import ZERO, Money, quantize_unit
from backend.app.core.database import Base

PRINT_STATUSES = ("completed", "failed", "cancelled")
PRINT_SOURCES = ("bambuddy", "manual")
EXPENSE_CATEGORIES = ("spool", "part", "tool", "supplies", "other")
MOVEMENT_KINDS = ("production", "sale", "adjustment")


class BizSchemaVersion(Base):
    """Highest fork migration applied (see migrations.py)."""

    __tablename__ = "biz_schema_version"

    id: Mapped[int] = mapped_column(primary_key=True)
    version: Mapped[int] = mapped_column(Integer, default=0)
    applied_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class BizRateSet(Base):
    """One immutable version of the rates. Editing the rates adds a row.

    The filament and electricity prices are copies of upstream's settings
    (see services/rates.py), kept here so past records can show them.

    ``printer_power_kw``, ``machine_eur_per_hour`` and ``labour_eur_per_hour``
    are retired: no cost uses them. Older rows keep what was in force then.
    """

    __tablename__ = "biz_rate_set"

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    filament_eur_per_kg: Mapped[Decimal] = mapped_column(Money)
    energy_eur_per_kwh: Mapped[Decimal] = mapped_column(Money)
    printer_power_kw: Mapped[Decimal] = mapped_column(Money, default=Decimal(0))
    machine_eur_per_hour: Mapped[Decimal] = mapped_column(Money, default=Decimal(0))
    labour_eur_per_hour: Mapped[Decimal] = mapped_column(Money, default=Decimal(0))
    price_multiplier: Mapped[Decimal] = mapped_column(Money)
    rounding_rule: Mapped[str] = mapped_column(String(20))
    cost_window: Mapped[int] = mapped_column(Integer, default=5)
    note: Mapped[str | None] = mapped_column(String(255), nullable=True)


class BizSpoolPrice(Base):
    """Retired: roll prices entered before spool prices moved to the inventory.

    Schema step 2 copied them to upstream's ``spool.cost_per_kg``, the only
    price in use. The rows stay as a record of what was entered.
    """

    __tablename__ = "biz_spool_price"

    id: Mapped[int] = mapped_column(primary_key=True)
    spool_id: Mapped[int] = mapped_column(Integer, unique=True, index=True)  # upstream spool.id
    roll_price: Mapped[Decimal] = mapped_column(Money)
    roll_grams: Mapped[int] = mapped_column(Integer)
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())


class BizPrint(Base):
    """A print (one plate), copied from Bambuddy's print log or entered by hand.

    Costs are computed once, with the rate set in force, and kept: later rate
    changes or upstream edits do not change past records.
    """

    __tablename__ = "biz_print"
    __table_args__ = (UniqueConstraint("print_log_entry_id", name="uq_biz_print_log_entry"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(20))
    print_log_entry_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # upstream print_log_entries.id
    upstream_archive_ref: Mapped[int | None] = mapped_column(Integer, nullable=True)  # upstream print_archives.id
    name: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(20))
    started_at: Mapped[datetime] = mapped_column(DateTime)
    duration_seconds: Mapped[int] = mapped_column(Integer, default=0)
    total_grams: Mapped[Decimal] = mapped_column(Money)
    energy_kwh: Mapped[Decimal] = mapped_column(Money)
    energy_measured: Mapped[bool] = mapped_column(Boolean, default=False)
    filament_cost: Mapped[Decimal] = mapped_column(Money)
    energy_cost: Mapped[Decimal] = mapped_column(Money)
    machine_cost: Mapped[Decimal] = mapped_column(Money)
    total_cost: Mapped[Decimal] = mapped_column(Money)
    rate_set_id: Mapped[int] = mapped_column(ForeignKey("biz_rate_set.id"))
    thumbnail_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # Grams of an assigned print that were for the owners, not for the products.
    personal_part: Mapped[Decimal] = mapped_column(Money, default=ZERO, server_default=text("0"))
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    filaments: Mapped[list["BizPrintFilament"]] = relationship(
        back_populates="print", cascade="all, delete-orphan", lazy="selectin", order_by="BizPrintFilament.id"
    )
    allocations: Mapped[list["BizAllocation"]] = relationship(
        back_populates="print", cascade="all, delete-orphan", lazy="selectin", order_by="BizAllocation.id"
    )

    @property
    def unallocated(self) -> bool:
        """Not assigned to a product: the owners' own use, not the business's."""
        return not self.allocations

    @property
    def personal_grams(self) -> Decimal:
        return self.total_grams if self.unallocated else self.personal_part

    @property
    def personal_cost(self) -> Decimal:
        return self.total_cost if self.unallocated else self.cost_of(self.personal_part)

    def cost_of(self, grams: Decimal) -> Decimal:
        """The cost of some of the print's grams, in proportion."""
        return quantize_unit(self.total_cost * grams / self.total_grams) if grams else ZERO

    @property
    def is_expense(self) -> bool:
        """Failed and cancelled prints are a general expense, not product cost."""
        return self.status != "completed"


class BizSkippedPrint(Base):
    """A Bambuddy print deleted from the module, so the automatic copy leaves it out."""

    __tablename__ = "biz_skipped_print"

    id: Mapped[int] = mapped_column(primary_key=True)
    print_log_entry_id: Mapped[int] = mapped_column(Integer, unique=True)  # upstream print_log_entries.id


class BizPrintFilament(Base):
    __tablename__ = "biz_print_filament"

    id: Mapped[int] = mapped_column(primary_key=True)
    print_id: Mapped[int] = mapped_column(ForeignKey("biz_print.id", ondelete="CASCADE"), index=True)
    material: Mapped[str | None] = mapped_column(String(50), nullable=True)
    color: Mapped[str | None] = mapped_column(String(50), nullable=True)
    spool_ref: Mapped[int | None] = mapped_column(Integer, nullable=True)  # upstream spool.id
    grams: Mapped[Decimal] = mapped_column(Money)
    eur_per_kg: Mapped[Decimal] = mapped_column(Money)
    cost: Mapped[Decimal] = mapped_column(Money)

    print: Mapped[BizPrint] = relationship(back_populates="filaments")


class BizProduct(Base):
    """A figurine in the catalogue."""

    __tablename__ = "biz_product"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    sku: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    photo_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    reference_grams: Mapped[Decimal | None] = mapped_column(Money, nullable=True)  # per piece
    labour_minutes: Mapped[Decimal] = mapped_column(Money, default=Decimal(0))  # retired, unused
    multiplier: Mapped[Decimal | None] = mapped_column(Money, nullable=True)  # None: rate default
    rounding_rule: Mapped[str | None] = mapped_column(String(20), nullable=True)  # None: rate default
    manual_price: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())

    extras: Mapped[list["BizProductExtra"]] = relationship(
        back_populates="product", cascade="all, delete-orphan", lazy="selectin", order_by="BizProductExtra.id"
    )

    @property
    def extras_cost(self) -> Decimal:
        return sum((e.unit_cost for e in self.extras), Decimal(0))


class BizProductExtra(Base):
    """Per-piece extra: paint, keyring, packaging..."""

    __tablename__ = "biz_product_extra"

    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("biz_product.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    unit_cost: Mapped[Decimal] = mapped_column(Money)

    product: Mapped[BizProduct] = relationship(back_populates="extras")


class BizAllocation(Base):
    """Part of a completed print assigned to a product."""

    __tablename__ = "biz_allocation"

    id: Mapped[int] = mapped_column(primary_key=True)
    print_id: Mapped[int] = mapped_column(ForeignKey("biz_print.id", ondelete="CASCADE"), index=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("biz_product.id"), index=True)
    good: Mapped[int] = mapped_column(Integer, default=0)
    rejected: Mapped[int] = mapped_column(Integer, default=0)
    grams_override: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    grams: Mapped[Decimal] = mapped_column(Money)  # weight used for the split
    cost_share: Mapped[Decimal] = mapped_column(Money)  # part of the print's total cost
    unit_cost: Mapped[Decimal | None] = mapped_column(Money, nullable=True)  # cost_share / good

    print: Mapped[BizPrint] = relationship(back_populates="allocations")
    product: Mapped[BizProduct] = relationship(lazy="selectin")


class BizChannel(Base):
    """Where a sale is made. Fees are ready for online sales; physical sales have none."""

    __tablename__ = "biz_channel"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    fee_pct: Mapped[Decimal] = mapped_column(Money, default=Decimal(0))  # percent of the sale
    fee_fixed: Mapped[Decimal] = mapped_column(Money, default=Decimal(0))  # per sale
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class BizSale(Base):
    """One sale line. Price, cost and fee are frozen when it is recorded."""

    __tablename__ = "biz_sale"

    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("biz_product.id"), index=True)
    channel_id: Mapped[int] = mapped_column(ForeignKey("biz_channel.id"), index=True)
    sold_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    quantity: Mapped[int] = mapped_column(Integer)
    unit_price: Mapped[Decimal] = mapped_column(Money)
    unit_cost: Mapped[Decimal | None] = mapped_column(Money, nullable=True)  # product cost when sold
    revenue: Mapped[Decimal] = mapped_column(Money)
    cost: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    fee: Mapped[Decimal] = mapped_column(Money)
    profit: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    rate_set_id: Mapped[int] = mapped_column(ForeignKey("biz_rate_set.id"))
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    product: Mapped[BizProduct] = relationship(lazy="selectin")
    channel: Mapped[BizChannel] = relationship(lazy="selectin")


class BizExpense(Base):
    """Money paid by the business: a spool, a nozzle, a belt, a tool...

    Counts in the balance of its month. It has nothing to do with the
    production cost, which is what making one piece takes.

    A priced spool of the inventory has a row here (``spool_ref``), kept in
    step by services/expenses.py and left behind when the spool is deleted.
    """

    __tablename__ = "biz_expense"
    __table_args__ = (Index("uq_biz_expense_spool_ref", "spool_ref", unique=True),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    amount: Mapped[Decimal] = mapped_column(Money)
    spent_on: Mapped[date] = mapped_column(Date, index=True)  # local day, no time zone
    category: Mapped[str] = mapped_column(String(20), default="other", server_default="other")
    shop: Mapped[str | None] = mapped_column(String(200), nullable=True)
    spool_ref: Mapped[int | None] = mapped_column(Integer, nullable=True)  # upstream spool.id
    # A spool left out of the costs (not bought by the business). Kept, or it would come back.
    hidden: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class BizStockMovement(Base):
    """A change in stock. Stock on hand is the sum of quantities.

    production: good pieces of a completed print (kept in step with its split);
    sale: minus the quantity sold; adjustment: counted by hand, either sign.
    """

    __tablename__ = "biz_stock_movement"

    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("biz_product.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))
    quantity: Mapped[int] = mapped_column(Integer)  # signed
    occurred_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    print_id: Mapped[int | None] = mapped_column(
        ForeignKey("biz_print.id", ondelete="CASCADE"), nullable=True, index=True
    )
    sale_id: Mapped[int | None] = mapped_column(
        ForeignKey("biz_sale.id", ondelete="CASCADE"), nullable=True, index=True
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class BizQuote(Base):
    """A saved quote from the calculator, with its rates and results frozen."""

    __tablename__ = "biz_quote"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    rate_set_id: Mapped[int] = mapped_column(ForeignKey("biz_rate_set.id"))
    quantity: Mapped[int] = mapped_column(Integer)
    unit_cost: Mapped[Decimal] = mapped_column(Money)
    unit_price: Mapped[Decimal] = mapped_column(Money)
    total_price: Mapped[Decimal] = mapped_column(Money)
    input_json: Mapped[str] = mapped_column(Text)  # QuoteIn as sent
    result_json: Mapped[str] = mapped_column(Text)  # QuoteOut as computed
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class BizApiKeyAccess(Base):
    """What an upstream API key may do in the module (see access.py). No row: nothing."""

    __tablename__ = "biz_api_key_access"

    id: Mapped[int] = mapped_column(primary_key=True)
    api_key_ref: Mapped[int] = mapped_column(Integer, unique=True, index=True)  # upstream api_keys.id
    key_prefix: Mapped[str] = mapped_column(String(20))  # tells the key from a later one with the same id
    can_read: Mapped[bool] = mapped_column(Boolean, default=False)
    can_manage: Mapped[bool] = mapped_column(Boolean, default=False)
