"""Channels, sales and stock.

Stock on hand is the sum of ``biz_stock_movement`` rows. Production rows
follow a print's split (rewritten whenever the split changes), sale rows
follow their sale, and adjustments are entered by hand.
"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from sqlalchemy import case, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.business import costing
from backend.app.business.models import BizChannel, BizPrint, BizProduct, BizSale, BizStockMovement
from backend.app.business.money import ZERO, quantize_unit
from backend.app.business.services.products import product_cost
from backend.app.business.services.rates import current_rate_set

DEFAULT_CHANNEL = "Venta física"


class SaleError(ValueError):
    """A sale that cannot be recorded as asked."""


async def default_channel(db: AsyncSession) -> BizChannel:
    """The first active channel; seeds "Venta física" (no fees) on first use."""
    channel = (
        await db.execute(select(BizChannel).where(BizChannel.active.is_(True)).order_by(BizChannel.id).limit(1))
    ).scalar_one_or_none()
    if channel is None:
        channel = (await db.execute(select(BizChannel).order_by(BizChannel.id).limit(1))).scalar_one_or_none()
    if channel is None:
        channel = BizChannel(name=DEFAULT_CHANNEL, fee_pct=ZERO, fee_fixed=ZERO, active=True)
        db.add(channel)
        await db.flush()
    return channel


async def sync_production(db: AsyncSession, record: BizPrint) -> None:
    """Make the print's production movements match its current split."""
    await db.execute(
        delete(BizStockMovement).where(BizStockMovement.print_id == record.id, BizStockMovement.kind == "production")
    )
    if record.status != "completed":
        return
    for allocation in record.allocations:
        if allocation.good > 0:
            db.add(
                BizStockMovement(
                    product_id=allocation.product_id,
                    kind="production",
                    quantity=allocation.good,
                    occurred_at=record.started_at,
                    print_id=record.id,
                )
            )
    await db.flush()


async def delete_print_movements(db: AsyncSession, print_id: int) -> None:
    await db.execute(delete(BizStockMovement).where(BizStockMovement.print_id == print_id))


@dataclass(frozen=True)
class SaleRequest:
    product_id: int
    quantity: int
    sold_at: datetime
    channel_id: int | None = None
    unit_price: Decimal | None = None  # None: the product's current price
    notes: str | None = None


async def create_sale(db: AsyncSession, req: SaleRequest) -> BizSale:
    if req.quantity <= 0:
        raise SaleError("The quantity must be at least 1.")
    product = await db.get(BizProduct, req.product_id)
    if product is None:
        raise SaleError(f"Product {req.product_id} does not exist.")
    channel = await db.get(BizChannel, req.channel_id) if req.channel_id is not None else await default_channel(db)
    if channel is None:
        raise SaleError(f"Channel {req.channel_id} does not exist.")
    rate_set = await current_rate_set(db)
    cost = await product_cost(db, product, rate_set)
    unit_price = req.unit_price
    if unit_price is None:
        if cost.price is None:
            raise SaleError("This product has no price yet: enter the sale price.")
        unit_price = cost.price.price
    amounts = costing.sale_amounts(req.quantity, unit_price, cost.cost_per_piece, channel.fee_pct, channel.fee_fixed)
    sale = BizSale(
        product_id=product.id,
        product=product,
        channel_id=channel.id,
        channel=channel,
        sold_at=req.sold_at,
        quantity=req.quantity,
        unit_price=quantize_unit(unit_price),
        unit_cost=cost.cost_per_piece,
        revenue=amounts.revenue,
        cost=amounts.cost,
        fee=amounts.fee,
        profit=amounts.profit,
        rate_set_id=rate_set.id,
        notes=req.notes,
    )
    db.add(sale)
    await db.flush()
    db.add(
        BizStockMovement(
            product_id=product.id, kind="sale", quantity=-req.quantity, occurred_at=req.sold_at, sale_id=sale.id
        )
    )
    await db.flush()
    return sale


async def delete_sale(db: AsyncSession, sale: BizSale) -> None:
    await db.execute(delete(BizStockMovement).where(BizStockMovement.sale_id == sale.id))
    await db.delete(sale)


@dataclass(frozen=True)
class StockLine:
    product_id: int
    produced: int
    sold: int
    adjusted: int

    @property
    def on_hand(self) -> int:
        return self.produced - self.sold + self.adjusted


async def stock_levels(db: AsyncSession) -> dict[int, StockLine]:
    m = BizStockMovement
    rows = await db.execute(
        select(
            m.product_id,
            func.coalesce(func.sum(case((m.kind == "production", m.quantity), else_=0)), 0),
            func.coalesce(func.sum(case((m.kind == "sale", -m.quantity), else_=0)), 0),
            func.coalesce(func.sum(case((m.kind == "adjustment", m.quantity), else_=0)), 0),
        ).group_by(m.product_id)
    )
    return {
        pid: StockLine(product_id=pid, produced=int(p), sold=int(s), adjusted=int(a)) for pid, p, s, a in rows.all()
    }


async def product_in_use(db: AsyncSession, product_id: int) -> bool:
    """True when sales or stock movements refer to the product."""
    for model in (BizSale, BizStockMovement):
        if (await db.execute(select(model.id).where(model.product_id == product_id).limit(1))).first():
            return True
    return False


async def stock_on_hand(db: AsyncSession, product_id: int) -> int:
    total = await db.execute(
        select(func.coalesce(func.sum(BizStockMovement.quantity), 0)).where(BizStockMovement.product_id == product_id)
    )
    return int(total.scalar_one())
