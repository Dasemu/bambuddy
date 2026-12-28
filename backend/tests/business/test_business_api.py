"""Business module API: rates, spool prices, prints, plate split, products, quote."""

import io
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest
from httpx import AsyncClient
from PIL import Image

from backend.app.business.models import BizRateSet
from backend.app.models.archive import PrintArchive
from backend.app.models.print_log import PrintLogEntry
from backend.app.models.spool import Spool
from backend.app.models.spool_usage_history import SpoolUsageHistory

pytestmark = pytest.mark.integration

API = "/api/v1/business"
BAMBUDDY_PRICES = {"default_filament_cost": 20, "energy_cost_per_kwh": 0.20}
RATES = {
    "price_multiplier": "2.5",
    "rounding_rule": "end_90",
}
T0 = datetime(2026, 12, 1, 10, 0, 0)


async def _set_bambuddy_prices(client: AsyncClient, **changes) -> None:
    resp = await client.patch("/api/v1/settings", json={**BAMBUDDY_PRICES, **changes})
    assert resp.status_code == 200, resp.text


async def _set_rates(client: AsyncClient, **changes) -> dict:
    await _set_bambuddy_prices(client)
    resp = await client.put(f"{API}/rates", json={**RATES, **changes})
    assert resp.status_code == 200, resp.text
    return resp.json()


async def _manual_print(client: AsyncClient, **overrides) -> dict:
    body = {
        "name": "Placa dragones",
        "status": "completed",
        "started_at": T0.isoformat(),
        "duration_minutes": 120,
        "filaments": [{"grams": "85", "material": "PLA"}],
    }
    body.update(overrides)
    resp = await client.post(f"{API}/prints", json=body)
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _product(client: AsyncClient, **overrides) -> dict:
    body = {"name": "Dragón", "reference_grams": "20", "extras": []}
    body.update(overrides)
    resp = await client.post(f"{API}/products", json=body)
    assert resp.status_code == 201, resp.text
    return resp.json()


class TestRates:
    async def test_filament_and_energy_prices_follow_bambuddy_settings(self, async_client: AsyncClient):
        await _set_bambuddy_prices(async_client, default_filament_cost=21.5, energy_cost_per_kwh=0.18)
        resp = await async_client.get(f"{API}/rates")
        assert resp.status_code == 200
        body = resp.json()
        assert D(body["filament_eur_per_kg"]) == D("21.5")
        assert D(body["energy_eur_per_kwh"]) == D("0.18")
        assert body["rounding_rule"] == "end_90"

        kept = (await async_client.put(f"{API}/rates", json={"price_multiplier": "3"})).json()
        await _set_bambuddy_prices(async_client, default_filament_cost=30, energy_cost_per_kwh=0.18)
        changed = (await async_client.get(f"{API}/rates")).json()
        assert changed["id"] != kept["id"]
        assert D(changed["filament_eur_per_kg"]) == D(30)
        assert D(changed["price_multiplier"]) == D(3)
        assert (await async_client.get(f"{API}/rates")).json()["id"] == changed["id"]  # no change, no version

    async def test_bambuddy_prices_cannot_be_set_here(self, async_client: AsyncClient):
        for field in ("filament_eur_per_kg", "energy_eur_per_kwh"):
            assert (await async_client.put(f"{API}/rates", json={field: "9"})).status_code == 422

    async def test_free_electricity_is_a_price(self, async_client: AsyncClient):
        """0 EUR/kWh means free, not "not set": the default price must not come back."""
        await _set_bambuddy_prices(async_client, energy_cost_per_kwh=0)
        assert D((await async_client.get(f"{API}/rates")).json()["energy_eur_per_kwh"]) == 0
        body = await _manual_print(async_client)
        assert body["energy_cost"] == "0.0000"
        assert body["total_cost"] == body["filament_cost"]

    async def test_retired_rates_are_refused_and_not_used(self, async_client: AsyncClient, db_session):
        for field in ("printer_power_kw", "machine_eur_per_hour", "labour_eur_per_hour"):
            assert (await async_client.put(f"{API}/rates", json={field: "9"})).status_code == 422
        await _set_bambuddy_prices(async_client)
        old = {"printer_power_kw": D(9), "machine_eur_per_hour": D(9), "labour_eur_per_hour": D(9)}
        prices = {"filament_eur_per_kg": D(20), "energy_eur_per_kwh": D("0.2"), "price_multiplier": D(2)}
        db_session.add(BizRateSet(**old, **prices, rounding_rule="none"))
        await db_session.commit()
        assert (await _manual_print(async_client))["total_cost"] == "1.7480"

    async def test_update_adds_a_version(self, async_client: AsyncClient):
        await _set_bambuddy_prices(async_client)
        first = (await async_client.get(f"{API}/rates")).json()
        second = await _set_rates(async_client, price_multiplier="2,75")
        assert second["id"] != first["id"]
        assert second["price_multiplier"] == "2.7500"
        history = (await async_client.get(f"{API}/rates/history")).json()
        assert [h["id"] for h in history][:2] == [second["id"], first["id"]]

    async def test_invalid_values_rejected(self, async_client: AsyncClient):
        assert (await async_client.put(f"{API}/rates", json={"price_multiplier": "0"})).status_code == 422
        assert (await async_client.put(f"{API}/rates", json={"rounding_rule": "nope"})).status_code == 422
        assert (await async_client.put(f"{API}/rates", json={"price_multiplier": "abc"})).status_code == 422


class TestManualPrints:
    async def test_costs_hand_calculated(self, async_client: AsyncClient):
        await _set_rates(async_client)
        body = await _manual_print(async_client)
        assert body["filament_cost"] == "1.7000"
        assert body["energy_cost"] == "0.0480"
        assert body["machine_cost"] == "0.0000"  # wear comes only from the printer in Bambuddy
        assert body["total_cost"] == "1.7480"
        assert body["unallocated"] is True
        assert body["is_expense"] is False

    async def test_past_prints_keep_their_rates(self, async_client: AsyncClient):
        await _set_rates(async_client)
        before = await _manual_print(async_client)
        await _set_bambuddy_prices(async_client, default_filament_cost=40)
        after = await _manual_print(async_client)
        again = (await async_client.get(f"{API}/prints/{before['id']}")).json()
        assert again["total_cost"] == "1.7480"
        assert again["rate_set_id"] == before["rate_set_id"]
        assert after["filament_cost"] == "3.4000"
        assert after["rate_set_id"] != before["rate_set_id"]

    async def test_failed_print_takes_only_rejected_pieces(self, async_client: AsyncClient):
        await _set_rates(async_client)
        failed = await _manual_print(async_client, status="failed")
        assert failed["is_expense"] is True
        assert failed["unallocated"] is True
        product = await _product(async_client)
        url = f"{API}/prints/{failed['id']}/allocations"
        assert (await async_client.put(url, json=[{"product_id": product["id"], "good": 1}])).status_code == 422
        resp = await async_client.put(url, json=[{"product_id": product["id"], "good": 0, "rejected": 2}])
        assert resp.status_code == 200, resp.text
        assert resp.json()["unallocated"] is False
        # A general expense: neither the piece cost nor the stock change.
        after = (await async_client.get(f"{API}/products/{product['id']}")).json()
        assert (after["cost"], after["stock"]) == (product["cost"], product["stock"])

    async def test_list_filters(self, async_client: AsyncClient):
        await _set_rates(async_client)
        done = await _manual_print(async_client)
        failed = await _manual_print(async_client, status="failed")
        cancelled = await _manual_print(async_client, status="cancelled")
        ids = lambda resp: {p["id"] for p in resp.json()}  # noqa: E731
        assert ids(await async_client.get(f"{API}/prints?expense=true")) == {failed["id"], cancelled["id"]}
        assert ids(await async_client.get(f"{API}/prints?unallocated=true")) == {
            done["id"],
            failed["id"],
            cancelled["id"],
        }
        assert ids(await async_client.get(f"{API}/prints?status=failed")) == {failed["id"]}

    async def test_explicit_kg_price_and_measured_energy(self, async_client: AsyncClient):
        await _set_rates(async_client)
        body = await _manual_print(
            async_client,
            filaments=[{"grams": "100", "eur_per_kg": "30"}, {"grams": "10"}],
            energy_kwh="0.5",
            duration_minutes=60,
        )
        assert body["filament_cost"] == "3.2000"  # 3.00 + 0.20
        assert body["energy_cost"] == "0.1000"
        assert body["energy_measured"] is True

    @pytest.mark.parametrize(
        "bad",
        [
            {"status": "stopped"},
            {"duration_minutes": -1},
            {"filaments": []},
            {"filaments": [{"grams": "-5"}]},
        ],
    )
    async def test_validation(self, async_client: AsyncClient, bad):
        body = {"name": "x", "status": "completed", "started_at": T0.isoformat(), "duration_minutes": 1}
        body["filaments"] = [{"grams": "1"}]
        body.update(bad)
        assert (await async_client.post(f"{API}/prints", json=body)).status_code == 422


class TestImport:
    async def test_imports_finished_prints_once(self, async_client: AsyncClient, db_session):
        await _set_rates(async_client)
        spool = Spool(material="PLA", color_name="Rojo", label_weight=1000, cost_per_kg=18.0)
        db_session.add(spool)
        await db_session.flush()
        archive = PrintArchive(
            filename="dragon.3mf",
            file_path="archive/dragon.3mf",
            file_size=1,
            extra_data={"filament_slots": [{"slot_id": 1, "used_g": 60, "type": "PLA"}, {"slot_id": 2, "used_g": 40}]},
        )
        db_session.add(archive)
        await db_session.flush()
        entries = [
            # Exact spool usage recorded for this run: 50 g at the spool's 18 EUR/kg.
            PrintLogEntry(
                archive_id=archive.id,
                print_name="Dragón",
                status="completed",
                started_at=T0,
                completed_at=T0 + timedelta(hours=2),
                duration_seconds=7200,
                filament_used_grams=50.0,
            ),
            # No usage rows: the 3MF slots scaled to the 50 g really used (30 + 20).
            PrintLogEntry(
                archive_id=archive.id,
                print_name="Dragón",
                status="failed",
                started_at=T0 + timedelta(days=1),
                duration_seconds=1800,
                filament_used_grams=50.0,
                energy_kwh=0.05,
            ),
            PrintLogEntry(
                print_name="Cancelada", status="stopped", started_at=T0 + timedelta(days=2), duration_seconds=60
            ),
            PrintLogEntry(print_name="Saltada", status="skipped", started_at=T0 + timedelta(days=3)),
            PrintLogEntry(print_name="En curso", status="printing", started_at=T0 + timedelta(days=4)),
        ]
        db_session.add_all(entries)
        await db_session.flush()
        db_session.add(
            SpoolUsageHistory(
                spool_id=spool.id,
                archive_id=archive.id,
                weight_used=50.0,
                status="completed",
                created_at=T0 + timedelta(hours=2, minutes=1),
            )
        )
        await db_session.commit()

        resp = await async_client.post(f"{API}/prints/import")
        assert resp.status_code == 200, resp.text
        result = resp.json()
        assert result["imported"] == 3
        by_status = {p["status"]: p for p in result["prints"]}
        completed = by_status["completed"]
        assert completed["filaments"][0]["spool_ref"] == spool.id
        assert completed["filaments"][0]["eur_per_kg"] == "18.0000"
        assert completed["filament_cost"] == "0.9000"
        assert completed["filaments"][0]["color"] == "Rojo"
        failed = by_status["failed"]
        assert [f["grams"] for f in failed["filaments"]] == ["30.0000", "20.0000"]
        assert failed["energy_measured"] is True
        assert failed["energy_cost"] == "0.0100"
        assert by_status["cancelled"]["name"] == "Cancelada"

        again = (await async_client.post(f"{API}/prints/import")).json()
        assert again["imported"] == 0

    async def test_costs_recorded_by_bambuddy_are_kept(self, async_client: AsyncClient, db_session):
        """Energy at the price of its hours and the printer's own wear, not the module's rates."""
        await _set_rates(async_client)
        common = {"status": "completed", "duration_seconds": 3600, "filament_used_grams": 10.0}
        db_session.add_all(
            [
                PrintLogEntry(
                    print_name="Medida",
                    printer_id=1,
                    started_at=T0,
                    energy_kwh=0.5,
                    energy_cost=0.04,
                    wear_cost=0.75,
                    **common,
                ),
                PrintLogEntry(print_name="Sin medir", printer_id=1, started_at=T0 + timedelta(hours=2), **common),
                PrintLogEntry(print_name="Sin enchufe", printer_id=2, started_at=T0 + timedelta(hours=4), **common),
            ]
        )
        await db_session.commit()
        prints = {p["name"]: p for p in (await async_client.post(f"{API}/prints/import")).json()["prints"]}
        assert prints["Medida"]["energy_cost"] == "0.0400"
        assert prints["Medida"]["machine_cost"] == "0.7500"
        assert prints["Medida"]["total_cost"] == "0.9900"  # 0.20 + 0.04 + 0.75
        # Not measured: the same printer's measured average, 0.5 kW x 1 h x 0.20.
        assert prints["Sin medir"]["energy_cost"] == "0.1000"
        assert prints["Sin medir"]["energy_measured"] is False
        assert prints["Sin medir"]["machine_cost"] == "0.0000"
        # A printer never measured: the general estimate, 0.12 kW x 1 h x 0.20.
        assert prints["Sin enchufe"]["energy_cost"] == "0.0240"

    async def test_sync_leaves_out_deleted_and_just_finished_prints(self, async_client: AsyncClient, db_session):
        now = datetime.now(UTC).replace(tzinfo=None)
        db_session.add_all(
            [
                PrintLogEntry(print_name="Vieja", status="completed", started_at=T0, completed_at=T0),
                PrintLogEntry(
                    print_name="Recién acabada",
                    status="completed",
                    started_at=now - timedelta(hours=1),
                    completed_at=now,
                    filament_used_grams=12.5,
                    quantity=3,
                ),
            ]
        )
        await db_session.commit()
        synced = (await async_client.post(f"{API}/prints/sync")).json()
        assert synced["imported"] == 1
        (settling,) = synced["settling"]
        assert settling["name"] == "Recién acabada ×3" and settling["total_grams"] == "12.5000"
        assert datetime.fromisoformat(settling["ready_at"]) == now + timedelta(minutes=15)
        (old,) = (await async_client.get(f"{API}/prints")).json()
        assert old["name"] == "Vieja"

        assert (await async_client.delete(f"{API}/prints/{old['id']}")).status_code == 204
        assert (await async_client.post(f"{API}/prints/sync")).json()["imported"] == 0
        # By hand, both come in, and the deleted one can be deleted again.
        result = (await async_client.post(f"{API}/prints/import")).json()
        assert {p["name"] for p in result["prints"]} == {"Vieja", "Recién acabada ×3"}
        again = next(p for p in result["prints"] if p["name"] == "Vieja")
        assert (await async_client.delete(f"{API}/prints/{again['id']}")).status_code == 204
        assert (await async_client.post(f"{API}/prints/sync")).json() == {"imported": 0, "settling": []}


class TestSpools:
    async def test_inventory_price_is_the_only_one(self, async_client: AsyncClient, db_session):
        await _set_rates(async_client)
        priced = Spool(material="PETG", label_weight=1000, cost_per_kg=18.0)
        unpriced = Spool(material="PLA", label_weight=1000)
        free = Spool(material="TPU", label_weight=250, cost_per_kg=0)
        db_session.add_all([priced, unpriced, free])
        await db_session.commit()
        ids = [priced.id, unpriced.id, free.id]

        spools = {s["spool_id"]: s for s in (await async_client.get(f"{API}/spools")).json()}
        assert [(spools[i]["eur_per_kg"], spools[i]["is_default_price"]) for i in ids] == [
            ("18.0000", False),
            ("20.0000", True),
            ("0.0000", False),
        ]
        body = await _manual_print(async_client, filaments=[{"grams": "100", "spool_id": i} for i in ids])
        assert [f["cost"] for f in body["filaments"]] == ["1.8000", "2.0000", "0.0000"]

        resp = await async_client.patch(f"/api/v1/inventory/spools/{priced.id}", json={"cost_per_kg": 30})
        assert resp.status_code == 200, resp.text
        body = await _manual_print(async_client, filaments=[{"grams": "100", "spool_id": priced.id}])
        assert body["filament_cost"] == "3.0000"


class TestProductsAndSplit:
    async def test_mixed_plate_split_by_grams_and_product_cost(self, async_client: AsyncClient):
        await _set_rates(async_client)
        dragon = await _product(async_client, extras=[{"name": "Pintura", "unit_cost": "0.80"}])
        keyring = await _product(async_client, name="Llavero", reference_grams="5")
        plate = await _manual_print(async_client, duration_minutes=120)  # total 1.7480

        resp = await async_client.put(
            f"{API}/prints/{plate['id']}/allocations",
            json=[
                {"product_id": dragon["id"], "good": 3, "rejected": 1},  # 4 x 20 g = 80
                {"product_id": keyring["id"], "good": 4},  # 4 x 5 g = 20
            ],
        )
        assert resp.status_code == 200, resp.text
        allocations = {a["product_id"]: a for a in resp.json()["allocations"]}
        assert allocations[dragon["id"]]["cost_share"] == "1.3984"  # 80 %
        assert allocations[keyring["id"]]["cost_share"] == "0.3496"  # 20 %
        assert allocations[dragon["id"]]["unit_cost"] == "0.4661"  # 1.3984 / 3 good
        assert resp.json()["unallocated"] is False

        detail = (await async_client.get(f"{API}/products/{dragon['id']}")).json()
        cost = detail["cost"]
        assert cost["good_pieces"] == 3 and cost["rejected_pieces"] == 1
        assert cost["production_per_piece"] == "0.4661"
        assert cost["extras_per_piece"] == "0.8000"
        assert cost["cost_per_piece"] == "1.2661"
        assert cost["price"]["price"] == "3.90"  # 1.2661 x 2.5 = 3.165 -> next .90
        assert cost["price"]["margin"] == "2.63"
        assert detail["history"][0]["print_id"] == plate["id"]

    async def test_grams_override_and_resplit(self, async_client: AsyncClient):
        await _set_rates(async_client)
        a = await _product(async_client, name="A")
        b = await _product(async_client, name="B")
        plate = await _manual_print(async_client)
        resp = await async_client.put(
            f"{API}/prints/{plate['id']}/allocations",
            json=[
                {"product_id": a["id"], "good": 1, "grams_override": "50"},
                {"product_id": b["id"], "good": 1, "grams_override": "50"},
            ],
        )
        shares = [D(x["cost_share"]) for x in resp.json()["allocations"]]
        assert shares == [D("0.8740"), D("0.8740")]
        assert sum(shares) == D(plate["total_cost"])
        cleared = await async_client.put(f"{API}/prints/{plate['id']}/allocations", json=[])
        assert cleared.json()["allocations"] == []
        assert cleared.json()["unallocated"] is True

    async def test_allocation_validation(self, async_client: AsyncClient):
        await _set_rates(async_client)
        product = await _product(async_client)
        plate = await _manual_print(async_client)
        url = f"{API}/prints/{plate['id']}/allocations"
        assert (await async_client.put(url, json=[{"product_id": 999, "good": 1}])).status_code == 422
        assert (await async_client.put(url, json=[{"product_id": product["id"], "good": 0}])).status_code == 422
        dup = [{"product_id": product["id"], "good": 1}, {"product_id": product["id"], "good": 2}]
        assert (await async_client.put(url, json=dup)).status_code == 422

    async def test_cost_window_averages_recent_runs(self, async_client: AsyncClient):
        await _set_rates(async_client, cost_window=2)
        product = await _product(async_client)
        for day, minutes in enumerate([600, 120, 120]):  # oldest run is expensive
            plate = await _manual_print(
                async_client, started_at=(T0 + timedelta(days=day)).isoformat(), duration_minutes=minutes
            )
            await async_client.put(
                f"{API}/prints/{plate['id']}/allocations", json=[{"product_id": product["id"], "good": 1}]
            )
        cost = (await async_client.get(f"{API}/products/{product['id']}")).json()["cost"]
        assert cost["batches"] == 2
        assert cost["production_per_piece"] == "1.7480"

    async def test_manual_price_override_and_patch(self, async_client: AsyncClient):
        await _set_rates(async_client)
        product = await _product(async_client)
        plate = await _manual_print(async_client)
        await async_client.put(
            f"{API}/prints/{plate['id']}/allocations", json=[{"product_id": product["id"], "good": 1}]
        )
        resp = await async_client.patch(
            f"{API}/products/{product['id']}", json={"manual_price": "12", "multiplier": "3"}
        )
        assert resp.status_code == 200, resp.text
        price = resp.json()["cost"]["price"]
        assert price["price"] == "12.00"
        assert price["is_override"] is True
        cleared = await async_client.patch(f"{API}/products/{product['id']}", json={"manual_price": None})
        assert cleared.json()["manual_price"] is None
        assert cleared.json()["multiplier"] == "3.0000"

    async def test_product_without_history_has_no_cost(self, async_client: AsyncClient):
        product = await _product(async_client)
        assert product["cost"]["cost_per_piece"] is None
        assert product["cost"]["price"] is None

    async def test_sku_unique_and_delete_rules(self, async_client: AsyncClient):
        await _set_rates(async_client)
        used = await _product(async_client, sku="DRG-01")
        assert (await async_client.post(f"{API}/products", json={"name": "Otro", "sku": "DRG-01"})).status_code == 409
        unused = await _product(async_client, name="Sin uso")
        plate = await _manual_print(async_client)
        await async_client.put(f"{API}/prints/{plate['id']}/allocations", json=[{"product_id": used["id"], "good": 1}])
        assert (await async_client.delete(f"{API}/products/{used['id']}")).status_code == 204
        assert (await async_client.delete(f"{API}/products/{unused['id']}")).status_code == 204
        listed = (await async_client.get(f"{API}/products?include_inactive=true")).json()
        assert [(p["name"], p["active"]) for p in listed] == [("Dragón", False)]

    async def test_photo_upload(self, async_client: AsyncClient, tmp_path, monkeypatch):
        from backend.app.business import api

        monkeypatch.setattr(api, "_photo_dir", lambda: tmp_path)
        product = await _product(async_client)
        buf = io.BytesIO()
        Image.new("RGB", (3000, 1500), "red").save(buf, format="PNG")
        resp = await async_client.post(
            f"{API}/products/{product['id']}/photo", files={"file": ("p.png", buf.getvalue(), "image/png")}
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["has_photo"] is True
        photo = await async_client.get(f"{API}/products/{product['id']}/photo")
        assert photo.headers["content-type"] == "image/jpeg"
        assert Image.open(io.BytesIO(photo.content)).size == (1600, 800)
        bad = await async_client.post(
            f"{API}/products/{product['id']}/photo", files={"file": ("x.png", b"not an image", "image/png")}
        )
        assert bad.status_code == 422


class TestQuote:
    async def test_hand_calculated_quote(self, async_client: AsyncClient):
        await _set_rates(async_client)
        resp = await async_client.post(
            f"{API}/quote",
            json={
                "grams_per_plate": "85",
                "print_minutes_per_plate": "120",
                "pieces_per_plate": 4,
                "quantity": 10,
                "extras_per_piece": "0,80",
            },
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["plates"] == 3
        assert body["plate_total"] == "1.7480"
        assert body["unit_cost"] == "1.2370"
        assert body["unit_price"]["price"] == "3.90"
        assert body["total_price"] == "39.00"

    async def test_quote_validation(self, async_client: AsyncClient):
        bad = {"grams_per_plate": "0", "print_minutes_per_plate": "1", "pieces_per_plate": 1, "quantity": 1}
        assert (await async_client.post(f"{API}/quote", json=bad)).status_code == 422


class TestAuth:
    async def test_routes_need_admin_when_auth_enabled(self, async_client: AsyncClient):
        await async_client.post(
            "/api/v1/auth/setup",
            json={
                "auth_enabled": True,
                "admin_username": "bizadmin",
                "admin_password": "BizAdmin1!",
            },  # pragma: allowlist secret
        )
        for method, path in [("get", "/rates"), ("get", "/products"), ("get", "/prints"), ("post", "/quote")]:
            resp = await getattr(async_client, method)(f"{API}{path}")
            assert resp.status_code == 401, path


async def _allocated_print(client: AsyncClient, product_id: int, good: int = 4, rejected: int = 0) -> dict:
    record = await _manual_print(client)
    resp = await client.put(
        f"{API}/prints/{record['id']}/allocations",
        json=[{"product_id": product_id, "good": good, "rejected": rejected}],
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


async def _stock(client: AsyncClient, product_id: int) -> dict:
    resp = await client.get(f"{API}/stock")
    assert resp.status_code == 200, resp.text
    return next(s for s in resp.json() if s["product_id"] == product_id)


class TestSalesAndStock:
    async def test_default_channel_is_physical_without_fees(self, async_client: AsyncClient):
        channels = (await async_client.get(f"{API}/channels")).json()
        assert [(c["name"], c["fee_pct"], c["fee_fixed"]) for c in channels] == [("Venta física", "0.0000", "0.0000")]

    async def test_sale_at_product_price_freezes_cost(self, async_client: AsyncClient):
        await _set_rates(async_client)
        product = await _product(async_client)
        await _allocated_print(async_client, product["id"])
        # plate 1.748 / 4 = 0.437 per piece; x 2.5 = 1.0925 -> 1.90
        resp = await async_client.post(
            f"{API}/sales", json={"product_id": product["id"], "quantity": 3, "sold_at": T0.isoformat()}
        )
        assert resp.status_code == 201, resp.text
        sale = resp.json()
        assert sale["unit_price"] == "1.9000"
        assert sale["unit_cost"] == "0.4370"
        assert (sale["revenue"], sale["cost"], sale["fee"], sale["profit"]) == ("5.70", "1.3110", "0.00", "4.3900")
        assert sale["margin_pct"] == "77.0"
        assert sale["channel_name"] == "Venta física"

        # A later rate change does not touch the recorded sale.
        await _set_rates(async_client, price_multiplier="4")
        again = (await async_client.get(f"{API}/sales")).json()[0]
        assert again["unit_cost"] == "0.4370" and again["profit"] == "4.3900"

    async def test_channel_fee_applies_to_new_sales_only(self, async_client: AsyncClient):
        await _set_rates(async_client)
        product = await _product(async_client)
        await _allocated_print(async_client, product["id"])
        resp = await async_client.post(
            f"{API}/channels", json={"name": "Tienda online", "fee_pct": "10", "fee_fixed": "0,35"}
        )
        assert resp.status_code == 201, resp.text
        channel = resp.json()
        sale = (
            await async_client.post(
                f"{API}/sales",
                json={
                    "product_id": product["id"],
                    "quantity": 2,
                    "unit_price": "9.90",
                    "channel_id": channel["id"],
                    "sold_at": T0.isoformat(),
                },
            )
        ).json()
        assert (sale["revenue"], sale["fee"], sale["profit"]) == ("19.80", "2.33", "16.6000")
        patched = await async_client.patch(f"{API}/channels/{channel['id']}", json={"fee_pct": "20"})
        assert patched.status_code == 200
        assert (await async_client.get(f"{API}/sales")).json()[0]["fee"] == "2.33"
        dup = await async_client.post(f"{API}/channels", json={"name": "tienda ONLINE"})
        assert dup.status_code == 409

    async def test_stock_follows_split_sales_and_adjustments(self, async_client: AsyncClient):
        await _set_rates(async_client)
        product = await _product(async_client)
        record = await _allocated_print(async_client, product["id"], good=4, rejected=1)
        assert (await _stock(async_client, product["id"]))["on_hand"] == 4

        sale = (
            await async_client.post(
                f"{API}/sales", json={"product_id": product["id"], "quantity": 5, "sold_at": T0.isoformat()}
            )
        ).json()
        stock = await _stock(async_client, product["id"])
        assert (stock["produced"], stock["sold"], stock["on_hand"], stock["value"]) == (4, 5, -1, None)

        adj = await async_client.post(
            f"{API}/stock/adjustments", json={"product_id": product["id"], "quantity": 2, "notes": "recuento"}
        )
        assert adj.status_code == 201, adj.text
        stock = await _stock(async_client, product["id"])
        assert (stock["adjusted"], stock["on_hand"]) == (2, 1)
        assert stock["value"] == "0.4370"

        # Re-splitting the plate rewrites its production.
        await async_client.put(
            f"{API}/prints/{record['id']}/allocations", json=[{"product_id": product["id"], "good": 6}]
        )
        assert (await _stock(async_client, product["id"]))["on_hand"] == 3

        # Deleting the sale returns its pieces; deleting the print removes its production.
        assert (await async_client.delete(f"{API}/sales/{sale['id']}")).status_code == 204
        assert (await _stock(async_client, product["id"]))["on_hand"] == 8
        assert (await async_client.delete(f"{API}/prints/{record['id']}")).status_code == 204
        stock = await _stock(async_client, product["id"])
        assert (stock["produced"], stock["on_hand"]) == (0, 2)

        kinds = [
            m["kind"] for m in (await async_client.get(f"{API}/stock/movements?product_id={product['id']}")).json()
        ]
        assert kinds == ["adjustment"]
        product_out = (await async_client.get(f"{API}/products/{product['id']}")).json()
        assert product_out["stock"] == 2

    async def test_sale_validation(self, async_client: AsyncClient):
        await _set_rates(async_client)
        product = await _product(async_client)
        no_price = await async_client.post(
            f"{API}/sales", json={"product_id": product["id"], "quantity": 1, "sold_at": T0.isoformat()}
        )
        assert no_price.status_code == 422  # no production yet: price must be entered
        manual = await async_client.post(
            f"{API}/sales",
            json={"product_id": product["id"], "quantity": 1, "unit_price": "5", "sold_at": T0.isoformat()},
        )
        assert manual.status_code == 201
        assert manual.json()["cost"] is None and manual.json()["profit"] is None
        for bad in [{"quantity": 0}, {"product_id": 9999}, {"channel_id": 9999}, {"unit_price": "-1"}]:
            body = {"product_id": product["id"], "quantity": 1, "unit_price": "5", "sold_at": T0.isoformat(), **bad}
            assert (await async_client.post(f"{API}/sales", json=body)).status_code == 422, bad
        zero = await async_client.post(f"{API}/stock/adjustments", json={"product_id": product["id"], "quantity": 0})
        assert zero.status_code == 422

    async def test_sold_product_is_deactivated_not_deleted(self, async_client: AsyncClient):
        await _set_rates(async_client)
        product = await _product(async_client)
        await async_client.post(
            f"{API}/sales",
            json={"product_id": product["id"], "quantity": 1, "unit_price": "5", "sold_at": T0.isoformat()},
        )
        assert (await async_client.delete(f"{API}/products/{product['id']}")).status_code == 204
        assert (await async_client.get(f"{API}/products/{product['id']}")).json()["active"] is False

    async def test_sale_time_stored_in_utc(self, async_client: AsyncClient):
        await _set_rates(async_client)
        product = await _product(async_client)
        sale = (
            await async_client.post(
                f"{API}/sales",
                json={
                    "product_id": product["id"],
                    "quantity": 1,
                    "unit_price": "5",
                    "sold_at": "2026-12-01T12:00:00+01:00",
                },
            )
        ).json()
        assert sale["sold_at"].startswith("2026-12-01T11:00:00")


class TestExpenses:
    async def test_create_list_and_delete(self, async_client: AsyncClient):
        for name, day in [("Boquilla 0.4", "2026-12-03"), ("Correas", "2026-12-20")]:
            body = {"name": name, "amount": "12,5", "spent_on": day}
            resp = await async_client.post(f"{API}/expenses", json=body)
            assert resp.status_code == 201, resp.text
            assert resp.json()["amount"] == "12.50"
        listed = (await async_client.get(f"{API}/expenses")).json()
        assert [e["name"] for e in listed] == ["Correas", "Boquilla 0.4"]
        assert (await async_client.delete(f"{API}/expenses/{listed[0]['id']}")).status_code == 204
        assert (await async_client.delete(f"{API}/expenses/{listed[0]['id']}")).status_code == 404
        assert len((await async_client.get(f"{API}/expenses")).json()) == 1

    async def test_details_can_be_corrected(self, async_client: AsyncClient):
        body = {"name": "Correa", "amount": "8", "spent_on": "2026-12-03", "category": "part", "shop": "Tienda"}
        expense = (await async_client.post(f"{API}/expenses", json=body)).json()
        url = f"{API}/expenses/{expense['id']}"
        changed = (await async_client.patch(url, json={"amount": "9,50", "shop": None})).json()
        assert (changed["amount"], changed["shop"], changed["name"]) == ("9.50", None, "Correa")
        for bad in ({"category": "spool"}, {"spool_ref": 1}, {"amount": "0"}):
            assert (await async_client.patch(url, json=bad)).status_code == 422, bad

    async def test_priced_spools_are_costs(self, async_client: AsyncClient, db_session):
        white = Spool(
            brand="eSUN",
            material="PLA+",
            color_name="White",
            cost_per_kg=11.2475,
            created_at=datetime(2026, 11, 30, 23, 30),
        )
        small = Spool(material="TPU", label_weight=250, cost_per_kg=40)
        db_session.add_all([white, small, Spool(material="PETG"), Spool(material="PLA", cost_per_kg=0)])
        await db_session.commit()

        async def costs() -> dict:
            listed = (await async_client.get(f"{API}/expenses")).json()
            assert len({e["spool_ref"] for e in listed}) == len(listed)
            return {e["name"]: e for e in listed}

        first = await costs()
        assert {n: e["amount"] for n, e in first.items()} == {"eSUN PLA+ White": "11.25", "TPU": "10.00"}
        assert first["TPU"]["category"] == "spool"

        # The inventory's price wins; only the day and the notes are set here.
        url = f"{API}/expenses/{first['eSUN PLA+ White']['id']}"
        assert (await async_client.patch(url, json={"amount": "3"})).status_code == 422
        assert (await async_client.patch(url, json={"spent_on": "2026-11-02"})).status_code == 200
        white.cost_per_kg = 12
        await db_session.commit()
        assert (await costs())["eSUN PLA+ White"]["amount"] == "12.00"
        assert (await costs())["eSUN PLA+ White"]["spent_on"] == "2026-11-02"

        # Left out, it stays out until it is counted again.
        assert (await async_client.delete(url)).status_code == 204
        assert set(await costs()) == {"TPU"}
        (out,) = (await async_client.get(f"{API}/expenses?excluded=true")).json()
        assert out["spool_ref"] == white.id
        assert (await async_client.post(f"{url}/restore")).status_code == 204
        assert set(await costs()) == {"TPU", "eSUN PLA+ White"}

        # A finished spool deleted from the inventory was still paid for.
        await db_session.delete(small)
        await db_session.commit()
        assert set(await costs()) == {"TPU", "eSUN PLA+ White"}

    async def test_amount_must_be_positive(self, async_client: AsyncClient):
        for amount in ("0", "-3", "abc"):
            body = {"name": "Boquilla", "amount": amount, "spent_on": "2026-12-03"}
            assert (await async_client.post(f"{API}/expenses", json=body)).status_code == 422, amount


class TestSavedQuotes:
    async def test_saved_quote_keeps_its_rates(self, async_client: AsyncClient):
        await _set_rates(async_client)
        body = {
            "name": "Pedido 10 dragones",
            "input": {
                "grams_per_plate": "85",
                "print_minutes_per_plate": "120",
                "pieces_per_plate": 4,
                "quantity": 10,
                "extras_per_piece": "0,80",
            },
        }
        resp = await async_client.post(f"{API}/quotes", json=body)
        assert resp.status_code == 201, resp.text
        saved = resp.json()
        assert saved["result"]["unit_cost"] == "1.2370"
        assert saved["result"]["total_price"] == "39.00"
        await _set_rates(async_client, price_multiplier="4")
        listed = (await async_client.get(f"{API}/quotes")).json()
        assert listed[0]["result"]["unit_cost"] == "1.2370"
        assert listed[0]["input"]["extras_per_piece"] == "0.8000"
        assert (await async_client.delete(f"{API}/quotes/{saved['id']}")).status_code == 204
        assert (await async_client.get(f"{API}/quotes")).json() == []
