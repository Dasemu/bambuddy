"""Monthly figures for the dashboard and the CSV export.

Months follow the business time zone (see config.business_timezone); stored
times are naive UTC. Money is summed as Decimal.

Definitions:
- production cost: total cost of completed prints made in the month;
- failure expense: total cost of failed and cancelled prints (never part of a
  product's cost);
- revenue, fees, cost of sales: from the sales recorded in the month, with the
  cost frozen on each sale (sales whose cost was unknown count no cost);
- gross profit: revenue - fees - cost of sales;
- purchases: what was paid in the month: spools, spare parts, tools...;
- net profit (the balance): revenue - fees - purchases. Production cost is not
  subtracted: its filament was already paid for when the spool was bought;
- failure rate: failed and cancelled prints / all prints, as a percentage.
"""

from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.business.config import business_timezone
from backend.app.business.models import BizPrint, BizSale
from backend.app.business.money import ZERO, quantize_cents
from backend.app.business.services import expenses as expense_service


@dataclass
class MonthFigures:
    month: str  # YYYY-MM
    prints: int = 0
    failed_prints: int = 0
    filament_grams: Decimal = ZERO
    failed_grams: Decimal = ZERO
    personal_grams: Decimal = ZERO  # not in filament_grams
    personal_cost: Decimal = ZERO
    production_cost: Decimal = ZERO
    failure_expense: Decimal = ZERO
    purchases: Decimal = ZERO
    pieces_good: int = 0
    pieces_rejected: int = 0
    units_sold: int = 0
    revenue: Decimal = ZERO
    fees: Decimal = ZERO
    cost_of_sales: Decimal = ZERO

    @property
    def gross_profit(self) -> Decimal:
        return quantize_cents(self.revenue - self.fees - self.cost_of_sales)

    @property
    def net_profit(self) -> Decimal:
        return quantize_cents(self.revenue - self.fees - self.purchases)

    @property
    def failure_rate(self) -> Decimal | None:
        if not self.prints:
            return None
        return (Decimal(self.failed_prints) * 100 / self.prints).quantize(Decimal("0.1"))


@dataclass
class ProductFigures:
    product_id: int
    name: str
    units_sold: int = 0
    revenue: Decimal = ZERO
    profit: Decimal = ZERO
    pieces_good: int = 0


@dataclass
class Dashboard:
    months: list[MonthFigures]
    totals: MonthFigures
    top_products: list[ProductFigures] = field(default_factory=list)


def month_key(value: datetime, tz: ZoneInfo) -> str:
    aware = value.replace(tzinfo=UTC) if value.tzinfo is None else value
    return aware.astimezone(tz).strftime("%Y-%m")


def month_range(start: date, end: date) -> list[str]:
    """Every month from start to end, both included, as YYYY-MM."""
    keys, y, m = [], start.year, start.month
    while (y, m) <= (end.year, end.month):
        keys.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return keys


def utc_bounds(first: str, last: str, tz: ZoneInfo) -> tuple[datetime, datetime]:
    """Naive UTC [start of first month, start of the month after last)."""
    y, m = map(int, first.split("-"))
    start = datetime(y, m, 1, tzinfo=tz)
    y, m = map(int, last.split("-"))
    y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    end = datetime(y, m, 1, tzinfo=tz)
    return start.astimezone(UTC).replace(tzinfo=None), end.astimezone(UTC).replace(tzinfo=None)


def add_print(fig: MonthFigures, record: BizPrint) -> None:
    fig.personal_grams += record.personal_grams
    fig.personal_cost += record.personal_cost
    if record.unallocated:
        return
    grams = record.total_grams - record.personal_grams
    cost = record.total_cost - record.personal_cost
    fig.prints += 1
    fig.filament_grams += grams
    if record.is_expense:
        fig.failed_prints += 1
        fig.failed_grams += grams
        fig.failure_expense += cost
    else:
        fig.production_cost += cost
        for allocation in record.allocations:
            fig.pieces_good += allocation.good
            fig.pieces_rejected += allocation.rejected


def add_sale(fig: MonthFigures, sale: BizSale) -> None:
    fig.units_sold += sale.quantity
    fig.revenue += sale.revenue
    fig.fees += sale.fee
    fig.cost_of_sales += sale.cost or ZERO


def _sum_into(total: MonthFigures, fig: MonthFigures) -> None:
    for name in (
        "prints",
        "failed_prints",
        "filament_grams",
        "failed_grams",
        "personal_grams",
        "personal_cost",
        "production_cost",
        "failure_expense",
        "purchases",
        "pieces_good",
        "pieces_rejected",
        "units_sold",
        "revenue",
        "fees",
        "cost_of_sales",
    ):
        setattr(total, name, getattr(total, name) + getattr(fig, name))


async def build_dashboard(
    db: AsyncSession, first: str, last: str, tz: ZoneInfo | None = None, top: int = 5
) -> Dashboard:
    """Figures for each month from ``first`` to ``last`` (YYYY-MM, included)."""
    tz = tz or business_timezone()
    keys = month_range(date.fromisoformat(f"{first}-01"), date.fromisoformat(f"{last}-01"))
    figures = {k: MonthFigures(month=k) for k in keys}
    start, end = utc_bounds(first, last, tz)

    prints = (
        (await db.execute(select(BizPrint).where(BizPrint.started_at >= start, BizPrint.started_at < end)))
        .scalars()
        .all()
    )
    products: dict[int, ProductFigures] = {}
    for record in prints:
        add_print(figures[month_key(record.started_at, tz)], record)
        if not record.is_expense:
            for allocation in record.allocations:
                pf = products.setdefault(
                    allocation.product_id, ProductFigures(allocation.product_id, allocation.product.name)
                )
                pf.pieces_good += allocation.good

    sales = (await db.execute(select(BizSale).where(BizSale.sold_at >= start, BizSale.sold_at < end))).scalars().all()
    for sale in sales:
        add_sale(figures[month_key(sale.sold_at, tz)], sale)
        pf = products.setdefault(sale.product_id, ProductFigures(sale.product_id, sale.product.name))
        pf.units_sold += sale.quantity
        pf.revenue += sale.revenue
        pf.profit += sale.profit if sale.profit is not None else ZERO  # unknown cost: no profit counted

    for expense in await expense_service.list_expenses(db, *expense_service.period(first, last)):
        figures[expense.spent_on.strftime("%Y-%m")].purchases += expense.amount

    totals = MonthFigures(month=f"{first}/{last}")
    for k in keys:
        _sum_into(totals, figures[k])
    ranked = sorted(products.values(), key=lambda p: (-p.revenue, -p.units_sold, -p.pieces_good, p.name.lower()))
    return Dashboard(months=[figures[k] for k in keys], totals=totals, top_products=ranked[:top])


def last_months(count: int, today: date | None = None, tz: ZoneInfo | None = None) -> tuple[str, str]:
    """(first, last) YYYY-MM for the ``count`` months ending with the current one."""
    tz = tz or business_timezone()
    today = today or datetime.now(tz).date()
    y, m = today.year, today.month
    last = f"{y:04d}-{m:02d}"
    for _ in range(count - 1):
        y, m = (y - 1, 12) if m == 1 else (y, m - 1)
    return f"{y:04d}-{m:02d}", last
