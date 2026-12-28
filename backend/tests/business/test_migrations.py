"""Fork schema management: tables created, version recorded, reruns are no-ops."""

from decimal import Decimal as D

import pytest
from sqlalchemy import insert, inspect, select, text

from backend.app.business import migrations, models
from backend.app.core.db_dialect import upsert_setting
from backend.app.models.settings import Settings
from backend.app.models.spool import Spool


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
        monkeypatch.setitem(migrations.STEPS, 99, step)
        assert await migrations.run_migrations(conn) == 99
        assert await migrations.run_migrations(conn) == 99
    assert calls == [1]


async def _upgrade_from_v1(conn, rates: list[tuple[str, str]], settings: dict[str, str]) -> dict[str, str]:
    """Upgrade a version 1 database with these (filament, energy) rates; the settings after it."""
    await migrations.run_migrations(conn)
    await conn.execute(text("UPDATE biz_schema_version SET version = 1"))
    for filament, energy in rates:
        await conn.execute(
            insert(models.BizRateSet).values(
                filament_eur_per_kg=D(filament), energy_eur_per_kwh=D(energy), rounding_rule="none", price_multiplier=1
            )
        )
    for key, value in settings.items():
        await upsert_setting(conn, Settings, key, value)
    assert await migrations.run_migrations(conn) == migrations.CURRENT_VERSION
    return dict((await conn.execute(select(Settings.key, Settings.value))).tuples().all())


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("rates", "settings", "expected"),
    [
        # Edited in the module: its price moves to the settings.
        (
            [("25", "0.15"), ("21.5", "0.2")],
            {"default_filament_cost": "25.0", "energy_cost_per_kwh": "0.15"},
            {"default_filament_cost": "21.5", "energy_cost_per_kwh": "0.2"},
        ),
        # Free electricity is a price like any other.
        (
            [("25", "0.15"), ("11", "0")],
            {"default_filament_cost": "25.0", "energy_cost_per_kwh": "0.18"},
            {"default_filament_cost": "11.0", "energy_cost_per_kwh": "0.0"},
        ),
        # Never edited in the module: the settings stand, changed or not.
        ([("25", "0.15")], {"default_filament_cost": "19.0"}, {"default_filament_cost": "19.0"}),
        # A sensor sets the electricity price.
        (
            [("25", "0.15"), ("25", "0.2")],
            {"energy_price_source": "homeassistant", "energy_cost_per_kwh": "0.09"},
            {"energy_price_source": "homeassistant", "energy_cost_per_kwh": "0.09"},
        ),
    ],
)
async def test_step_2_moves_default_prices(test_engine, rates, settings, expected):
    async with test_engine.begin() as conn:
        after = await _upgrade_from_v1(conn, rates, settings)
    assert {k: after.get(k) for k in expected} == expected
    assert len([k for k in after if k in ("default_filament_cost", "energy_cost_per_kwh")]) == len(
        [k for k in expected if k != "energy_price_source"]
    )


@pytest.mark.asyncio
async def test_step_2_moves_roll_prices(test_engine):
    async with test_engine.begin() as conn:
        for spool_id, cost in ((1, None), (2, 18.0), (3, 25.0)):
            await conn.execute(insert(Spool).values(id=spool_id, material="PLA", cost_per_kg=cost))
        for spool_id, grams in ((1, 750), (2, 1000), (99, 1000)):  # 99: a deleted spool
            await conn.execute(
                insert(models.BizSpoolPrice).values(spool_id=spool_id, roll_price=D("15"), roll_grams=grams)
            )
        await _upgrade_from_v1(conn, [], {})
        costs = dict((await conn.execute(select(Spool.id, Spool.cost_per_kg))).tuples().all())
    assert costs == {1: 20.0, 2: 15.0, 3: 25.0}


@pytest.mark.asyncio
async def test_step_3_adds_expense_details_and_leaves_unpriced_spools_out(test_engine):
    async with test_engine.begin() as conn:
        await migrations.run_migrations(conn)
        # The table as the previous release made it.
        await conn.execute(text("DROP TABLE biz_expense"))
        await conn.execute(text("ALTER TABLE biz_print DROP COLUMN personal_part"))
        await conn.execute(
            text(
                "CREATE TABLE biz_expense (id INTEGER PRIMARY KEY, name VARCHAR(200) NOT NULL, amount BIGINT NOT NULL,"
                " spent_on DATE NOT NULL, notes TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)"
            )
        )
        await conn.execute(
            text("INSERT INTO biz_expense (id, name, amount, spent_on) VALUES (1, 'Correa', 80000, '2026-12-03')")
        )
        for spool_id, cost in ((1, None), (2, 11.25)):
            await conn.execute(insert(Spool).values(id=spool_id, material="PETG", cost_per_kg=cost))
        await conn.execute(text("UPDATE biz_schema_version SET version = 2"))
        await migrations.run_migrations(conn)
        e = models.BizExpense
        rows = (await conn.execute(select(e.name, e.category, e.spool_ref, e.hidden).order_by(e.id))).all()
        indexes = await conn.run_sync(lambda c: {i["name"] for i in inspect(c).get_indexes("biz_expense")})
        assert "personal_part" in await conn.run_sync(
            lambda c: {col["name"] for col in inspect(c).get_columns("biz_print")}
        )
    assert rows == [("Correa", "other", None, False), ("PETG", "spool", 1, True)]
    assert "uq_biz_expense_spool_ref" in indexes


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
