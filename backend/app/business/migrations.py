"""Schema management for the fork's own tables.

Upstream has no Alembic: its ``create_all`` creates any new table (ours
included, once imported) and a long in-file script alters existing ones. The
fork mirrors that for its tables only: ``create_all`` for new tables, then
numbered steps for later changes, recorded in ``biz_schema_version``.

To change a fork table: add a step to ``STEPS`` (never edit an applied one),
written to work on both SQLite and PostgreSQL.
"""

import logging
import math
from collections.abc import Awaitable, Callable

from sqlalchemy import Table, insert, inspect, select, text, update
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.schema import CreateColumn

from backend.app.business import models
from backend.app.business.money import quantize_unit
from backend.app.core.database import Base

logger = logging.getLogger(__name__)

Step = Callable[[AsyncConnection], Awaitable[None]]


async def _prices_to_upstream(conn: AsyncConnection) -> None:
    """Step 2: one place per price. Copies what was entered in the module to Bambuddy.

    - Roll prices go to the spool's ``cost_per_kg``.
    - The default filament and electricity prices go to upstream's settings,
      if they were edited in the module after being seeded from there.

    The module's prices win because its costs were computed with them. What
    they replace is logged.
    """
    from backend.app.core.db_dialect import upsert_setting
    from backend.app.models.settings import Settings
    from backend.app.models.spool import Spool

    price = models.BizSpoolPrice
    rows = await conn.execute(
        select(price.spool_id, price.roll_price, price.roll_grams, Spool.cost_per_kg).join(
            Spool, Spool.id == price.spool_id
        )
    )
    for spool_id, roll_price, roll_grams, old in rows.all():
        if roll_grams <= 0:
            continue
        new = float(quantize_unit(roll_price / roll_grams * 1000))
        if old is not None and math.isclose(old, new, abs_tol=0.00005):
            continue
        logger.info("Fork: spool %s cost per kg %s -> %s", spool_id, old, new)
        await conn.execute(update(Spool).where(Spool.id == spool_id).values(cost_per_kg=new))

    rate = models.BizRateSet
    columns = select(rate.filament_eur_per_kg, rate.energy_eur_per_kwh)
    first = (await conn.execute(columns.order_by(rate.id).limit(1))).first()
    last = (await conn.execute(columns.order_by(rate.id.desc()).limit(1))).first()
    if first is None or last is None:
        return
    settings = dict((await conn.execute(select(Settings.key, Settings.value))).tuples().all())
    for key, seeded, value in (
        ("default_filament_cost", first.filament_eur_per_kg, last.filament_eur_per_kg),
        ("energy_cost_per_kwh", first.energy_eur_per_kwh, last.energy_eur_per_kwh),
    ):
        if value == seeded:
            continue
        if key == "energy_cost_per_kwh" and settings.get("energy_price_source") == "homeassistant":
            continue  # a sensor sets it
        logger.info("Fork: setting %s %s -> %s", key, settings.get(key), value)
        await upsert_setting(conn, Settings, key, str(float(value)))


async def _add_columns(conn: AsyncConnection, table: Table, *names: str) -> None:
    """Add the columns the table does not have yet, as the model defines them."""
    have = await conn.run_sync(lambda c: {col["name"] for col in inspect(c).get_columns(table.name)})
    for name in names:
        if name not in have:
            ddl = str(CreateColumn(table.c[name]).compile(dialect=conn.dialect))
            await conn.execute(text(f"ALTER TABLE {table.name} ADD COLUMN {ddl}"))


async def _expense_details(conn: AsyncConnection) -> None:
    """Step 3: category, shop and spool of an expense, and the personal part of a print.

    From here on, a priced spool of the inventory is a cost. The spools that had
    no price before that were not bought by the business: they start left out, so
    that pricing one later, for the cost of a piece, does not add it.
    """
    from backend.app.models.spool import Spool

    await _add_columns(conn, Base.metadata.tables["biz_print"], "personal_part")
    table = Base.metadata.tables["biz_expense"]
    await _add_columns(conn, table, "category", "shop", "spool_ref", "hidden")
    index = next(i for i in table.indexes if i.name == "uq_biz_expense_spool_ref")
    await conn.run_sync(lambda c: index.create(c, checkfirst=True))

    known = select(models.BizExpense.spool_ref).where(models.BizExpense.spool_ref.is_not(None))
    unpriced = select(Spool.id, Spool.brand, Spool.material, Spool.color_name, Spool.created_at).where(
        Spool.cost_per_kg.is_(None), Spool.id.not_in(known)
    )
    for spool in (await conn.execute(unpriced)).all():
        await conn.execute(
            insert(models.BizExpense).values(
                name=" ".join(p for p in (spool.brand, spool.material, spool.color_name) if p)[:200],
                amount=0,
                spent_on=spool.created_at.date(),
                category="spool",
                spool_ref=spool.id,
                hidden=True,
            )
        )


# version -> step. Version 1 is the initial schema, created by create_all.
STEPS: dict[int, Step] = {2: _prices_to_upstream, 3: _expense_details}

CURRENT_VERSION = max([1, *STEPS])


def business_tables():
    return [t for name, t in Base.metadata.tables.items() if name.startswith("biz_")]


async def run_migrations(conn: AsyncConnection) -> int:
    """Create missing fork tables and apply pending steps. Returns the version."""
    await conn.run_sync(lambda sync_conn: Base.metadata.create_all(sync_conn, tables=business_tables()))

    model = models.BizSchemaVersion
    row = (await conn.execute(select(model.id, model.version))).first()
    version = row.version if row else 0
    if version == 0:
        version = 1  # fresh install: create_all made the current schema
    for number in sorted(STEPS):
        if number > version:
            logger.info("Fork: applying business schema step %s", number)
            await STEPS[number](conn)
            version = number
    if row is None:
        await conn.execute(insert(model).values(version=version))
    elif row.version != version:
        await conn.execute(update(model).where(model.id == row.id).values(version=version))
    return version
