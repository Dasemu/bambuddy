"""What the business paid for. Spools come from Bambuddy's inventory.

A spool's price is entered in one place, the inventory. Each priced spool has
an expense that follows its price, name and shop; only its day and notes are
edited here. Deleting the spool leaves the expense: the money was spent. A
spool the business did not buy can be left out, and counted again later.
"""

from datetime import UTC, date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.business.config import business_timezone
from backend.app.business.costing import GRAMS_PER_KG
from backend.app.business.models import BizExpense
from backend.app.business.money import ZERO, quantize_cents, to_decimal


def _spool_name(spool) -> str:
    return " ".join(p for p in (spool.brand, spool.material, spool.subtype, spool.color_name) if p)[:200]


def _spool_price(spool) -> Decimal:
    """Price of the whole roll. Zero when it has none, or was free."""
    if not spool.cost_per_kg or not spool.label_weight:
        return ZERO
    return quantize_cents(to_decimal(spool.cost_per_kg) * spool.label_weight / GRAMS_PER_KG)


async def sync_spools(db: AsyncSession) -> None:
    """Make the spools' expenses match the inventory."""
    from backend.app.models.spool import Spool
    from backend.app.models.supplier import SpoolSupplier, Supplier

    query = select(BizExpense).where(BizExpense.spool_ref.is_not(None))
    known = {e.spool_ref: e for e in (await db.execute(query)).scalars()}
    bought_at = (
        select(SpoolSupplier.spool_id, Supplier.name)
        .join(Supplier, Supplier.id == SpoolSupplier.supplier_id)
        .where(SpoolSupplier.is_purchase_source.is_(True))
    )
    shops = dict((await db.execute(bought_at)).tuples().all())
    tz = business_timezone()
    for spool in (await db.execute(select(Spool))).scalars().all():
        amount = _spool_price(spool)
        expense = known.get(spool.id)
        if expense is None:
            if amount <= 0:
                continue
            day = spool.created_at.replace(tzinfo=UTC).astimezone(tz).date()
            expense = BizExpense(
                name=_spool_name(spool),
                amount=amount,
                spent_on=day,
                category="spool",
                shop=shops.get(spool.id),
                spool_ref=spool.id,
                hidden=False,
            )
            try:
                async with db.begin_nested():
                    db.add(expense)
            except IntegrityError:
                pass  # another request added it at the same time
        elif not expense.hidden:
            if amount <= 0:
                await db.delete(expense)
                continue
            expense.name, expense.amount, expense.shop = _spool_name(spool), amount, shops.get(spool.id)
    await db.flush()


def period(first: str, last: str):
    """Conditions for the expenses of these months (YYYY-MM). Their dates are local days."""
    y, m = map(int, last.split("-"))
    end = date(y + 1, 1, 1) if m == 12 else date(y, m + 1, 1)
    return BizExpense.spent_on >= date.fromisoformat(f"{first}-01"), BizExpense.spent_on < end


async def list_expenses(
    db: AsyncSession, *conditions, excluded: bool = False, limit: int | None = None
) -> list[BizExpense]:
    """Expenses in force, newest first; or the spools left out of them."""
    await sync_spools(db)
    query = select(BizExpense).where(BizExpense.hidden.is_(excluded), *conditions)
    query = query.order_by(BizExpense.spent_on.desc(), BizExpense.id.desc()).limit(limit)
    return list((await db.execute(query)).scalars().all())


async def delete_expense(db: AsyncSession, expense: BizExpense) -> None:
    """Delete an expense typed by hand, or leave a spool out of the costs."""
    if expense.spool_ref is None:
        await db.delete(expense)
    else:
        expense.hidden = True
