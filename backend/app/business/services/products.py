"""Product cost and price, from its recent production."""

from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.business import costing
from backend.app.business.models import BizAllocation, BizPrint, BizProduct, BizRateSet
from backend.app.business.money import ZERO, quantize_unit
from backend.app.business.services.rates import current_rate_set, to_rates


@dataclass(frozen=True)
class ProductCost:
    batches: int  # production runs averaged
    good_pieces: int
    rejected_pieces: int
    production_per_piece: Decimal | None  # plate cost per good piece, weighted average
    labour_per_piece: Decimal
    extras_per_piece: Decimal
    cost_per_piece: Decimal | None
    price: costing.PriceResult | None
    multiplier: Decimal
    rounding_rule: costing.RoundingRule


async def product_cost(db: AsyncSession, product: BizProduct, rate_set: BizRateSet | None = None) -> ProductCost:
    """Weighted average over the last N production runs (N = cost_window).

    Labour and extras use the current product values and rates.
    """
    rate_set = rate_set or await current_rate_set(db)
    rates = to_rates(rate_set)
    rows = (
        (
            await db.execute(
                select(BizAllocation)
                .join(BizPrint, BizPrint.id == BizAllocation.print_id)
                .where(BizAllocation.product_id == product.id)
                .where(BizPrint.status == "completed")
                .where(BizAllocation.good > 0)
                .order_by(BizPrint.started_at.desc(), BizAllocation.id.desc())
                .limit(rate_set.cost_window)
            )
        )
        .scalars()
        .all()
    )
    good = sum(r.good for r in rows)
    rejected = sum(r.rejected for r in rows)
    production = quantize_unit(sum((r.cost_share for r in rows), ZERO) / good) if good else None
    labour = costing.labour_cost(product.labour_minutes, rates)
    extras = quantize_unit(product.extras_cost)
    multiplier = product.multiplier or rates.price_multiplier
    rule = costing.RoundingRule(product.rounding_rule) if product.rounding_rule else rates.rounding_rule
    cost = costing.piece_cost(production, product.labour_minutes, extras, rates) if production is not None else None
    price = costing.price_for(cost, multiplier, rule, product.manual_price) if cost is not None else None
    return ProductCost(
        batches=len(rows),
        good_pieces=good,
        rejected_pieces=rejected,
        production_per_piece=production,
        labour_per_piece=labour,
        extras_per_piece=extras,
        cost_per_piece=cost,
        price=price,
        multiplier=multiplier,
        rounding_rule=rule,
    )
