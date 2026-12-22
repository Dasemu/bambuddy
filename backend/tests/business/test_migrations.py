"""Fork schema management: tables created, version recorded, reruns are no-ops."""

import pytest
from sqlalchemy import inspect, text

from backend.app.business import migrations


@pytest.mark.asyncio
async def test_creates_tables_and_records_version(test_engine):
    async with test_engine.begin() as conn:
        await conn.execute(text("DROP TABLE IF EXISTS biz_schema_version"))
        version = await migrations.run_migrations(conn)
        names = await conn.run_sync(lambda c: set(inspect(c).get_table_names()))
        rows = (await conn.execute(text("SELECT version FROM biz_schema_version"))).all()
    assert version == migrations.CURRENT_VERSION
    assert {t.name for t in migrations.business_tables()} <= names
    assert rows == [(migrations.CURRENT_VERSION,)]


@pytest.mark.asyncio
async def test_rerun_changes_nothing(test_engine):
    async with test_engine.begin() as conn:
        await migrations.run_migrations(conn)
        await migrations.run_migrations(conn)
        rows = (await conn.execute(text("SELECT version FROM biz_schema_version"))).all()
    assert len(rows) == 1


@pytest.mark.asyncio
async def test_pending_step_runs_once(test_engine, monkeypatch):
    calls = []

    async def step(conn):
        calls.append(1)

    async with test_engine.begin() as conn:
        await migrations.run_migrations(conn)
        monkeypatch.setitem(migrations.STEPS, 2, step)
        assert await migrations.run_migrations(conn) == 2
        assert await migrations.run_migrations(conn) == 2
    assert calls == [1]


def test_every_business_table_is_prefixed():
    from backend.app.business import models  # noqa: F401
    from backend.app.core.database import Base

    module_tables = {
        cls.__tablename__
        for cls in Base.registry._class_registry.values()
        if getattr(cls, "__module__", "").startswith("backend.app.business")
    }
    assert module_tables
    assert all(name.startswith("biz_") for name in module_tables)
