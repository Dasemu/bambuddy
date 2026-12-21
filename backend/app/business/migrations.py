"""Schema management for the fork's own tables.

Upstream has no Alembic: its ``create_all`` creates any new table (ours
included, once imported) and a long in-file script alters existing ones. The
fork mirrors that for its tables only: ``create_all`` for new tables, then
numbered steps for later changes, recorded in ``biz_schema_version``.

To change a fork table: add a step to ``STEPS`` (never edit an applied one),
written to work on both SQLite and PostgreSQL.
"""

import logging
from collections.abc import Awaitable, Callable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncConnection

from backend.app.business import models
from backend.app.core.database import Base

logger = logging.getLogger(__name__)

Step = Callable[[AsyncConnection], Awaitable[None]]

# version -> step. Version 1 is the initial schema, created by create_all.
STEPS: dict[int, Step] = {}

CURRENT_VERSION = max([1, *STEPS])


def business_tables():
    return [t for name, t in Base.metadata.tables.items() if name.startswith("biz_")]


async def run_migrations(conn: AsyncConnection) -> int:
    """Create missing fork tables and apply pending steps. Returns the version."""
    await conn.run_sync(lambda sync_conn: Base.metadata.create_all(sync_conn, tables=business_tables()))

    table = models.BizSchemaVersion.__table__
    row = (await conn.execute(select(table.c.id, table.c.version))).first()
    version = row.version if row else 0
    if version == 0:
        version = 1  # fresh install: create_all made the current schema
    for number in sorted(STEPS):
        if number > version:
            logger.info("Fork: applying business schema step %s", number)
            await STEPS[number](conn)
            version = number
    if row is None:
        await conn.execute(table.insert().values(version=version))
    elif row.version != version:
        await conn.execute(table.update().where(table.c.id == row.id).values(version=version))
    return version
