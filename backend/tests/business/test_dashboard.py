"""Dashboard figures and CSV export."""

from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient

from backend.app.business.config import business_timezone
from backend.app.business.services import dashboard as d
from backend.tests.business.test_business_api import API, _manual_print, _product, _set_rates

MADRID = ZoneInfo("Europe/Madrid")


class TestMonthHelpers:
    def test_month_range_crosses_years(self):
        assert d.month_range(date(2026, 11, 1), date(2027, 2, 1)) == ["2026-11", "2026-12", "2027-01", "2027-02"]
        assert d.month_range(date(2026, 5, 1), date(2026, 5, 1)) == ["2026-05"]

    def test_month_key_uses_local_time(self):
        # 23:30 UTC on 30 Nov is 00:30 on 1 Dec in Madrid (UTC+1 in winter)
        assert d.month_key(datetime(2026, 11, 30, 23, 30), MADRID) == "2026-12"
        assert d.month_key(datetime(2026, 11, 30, 22, 59), MADRID) == "2026-11"
        # summer time, UTC+2
        assert d.month_key(datetime(2026, 7, 31, 22, 30), MADRID) == "2026-08"

    def test_utc_bounds(self):
        start, end = d.utc_bounds("2026-12", "2026-12", MADRID)
        assert (start, end) == (datetime(2026, 11, 30, 23, 0), datetime(2026, 12, 31, 23, 0))

    def test_last_months(self):
        assert d.last_months(12, date(2026, 12, 22), MADRID) == ("2026-01", "2026-12")
        assert d.last_months(3, date(2027, 1, 5), MADRID) == ("2026-11", "2027-01")

    def test_timezone_setting(self, monkeypatch):
        monkeypatch.setenv("FORK_TIMEZONE", "America/Mexico_City")
        assert business_timezone().key == "America/Mexico_City"
        monkeypatch.setenv("FORK_TIMEZONE", "Not/AZone")
        monkeypatch.setenv("TZ", ":Europe/Lisbon")
        assert business_timezone().key == "Europe/Lisbon"
        monkeypatch.delenv("FORK_TIMEZONE")
        monkeypatch.delenv("TZ")
        assert business_timezone().key == "Europe/Madrid"

    def test_failure_rate(self):
        fig = d.MonthFigures(month="2026-12", prints=3, failed_prints=1)
        assert str(fig.failure_rate) == "33.3"
        assert d.MonthFigures(month="2026-12").failure_rate is None


@pytest.mark.integration
class TestDashboardApi:
    async def _seed(self, client: AsyncClient) -> dict:
        await _set_rates(client)
        product = await _product(client)
        done = await _manual_print(client, started_at="2026-12-05T10:00:00+00:00")
        await client.put(f"{API}/prints/{done['id']}/allocations", json=[{"product_id": product["id"], "good": 4}])
        failed = await _manual_print(client, status="failed", started_at="2026-12-06T10:00:00+00:00")
        await client.put(
            f"{API}/prints/{failed['id']}/allocations", json=[{"product_id": product["id"], "good": 0, "rejected": 1}]
        )
        await _manual_print(client, started_at="2026-10-01T10:00:00+00:00")  # outside December
        # 23:30 UTC on 30 Nov is already December in Madrid.
        resp = await client.post(
            f"{API}/sales",
            json={"product_id": product["id"], "quantity": 3, "sold_at": "2026-11-30T23:30:00+00:00"},
        )
        assert resp.status_code == 201, resp.text
        return product

    async def test_month_figures_hand_calculated(self, async_client: AsyncClient, monkeypatch):
        monkeypatch.setenv("FORK_TIMEZONE", "Europe/Madrid")
        product = await self._seed(async_client)
        resp = await async_client.get(f"{API}/dashboard?first=2026-11&last=2026-12")
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["timezone"] == "Europe/Madrid"
        nov, dec = body["months"]
        assert nov["month"] == "2026-11" and nov["prints"] == 0 and nov["revenue"] == "0.00"
        # Each print: 85 g, 2 h, total 1.748. One completed, one failed.
        assert (dec["prints"], dec["failed_prints"], dec["failure_rate"]) == (2, 1, "50.0")
        assert dec["filament_grams"] == "170.0000" and dec["failed_grams"] == "85.0000"
        assert (dec["production_cost"], dec["failure_expense"]) == ("1.75", "1.75")
        assert (dec["pieces_good"], dec["units_sold"]) == (4, 3)
        # Sale: 3 x 1.90 = 5.70; cost 3 x 0.437 = 1.311; gross 4.389 -> 4.39
        assert (dec["revenue"], dec["fees"], dec["cost_of_sales"]) == ("5.70", "0.00", "1.31")
        assert dec["gross_profit"] == "4.39"
        assert dec["net_profit"] == "5.70"  # nothing was paid this month; production is not subtracted
        assert body["totals"]["revenue"] == "5.70" and body["totals"]["prints"] == 2
        top = body["top_products"]
        assert [(p["product_id"], p["units_sold"], p["revenue"], p["profit"], p["pieces_good"]) for p in top] == [
            (product["id"], 3, "5.70", "4.39", 4)
        ]

    async def test_unassigned_prints_are_personal(self, async_client: AsyncClient):
        product = await self._seed(async_client)
        url = f"{API}/dashboard?first=2026-12&last=2026-12"
        before = (await async_client.get(url)).json()["totals"]
        own = [
            await _manual_print(async_client, status=status, started_at="2026-12-07T10:00:00+00:00")
            for status in ("completed", "failed")
        ]
        after = (await async_client.get(url)).json()["totals"]
        assert (after.pop("personal_grams"), after.pop("personal_cost")) == ("170.0000", "3.50")
        assert (before.pop("personal_grams"), before.pop("personal_cost")) == ("0.0000", "0.00")
        assert after == before
        # Assigned, it is the business's; with the split removed, personal again.
        split = f"{API}/prints/{own[0]['id']}/allocations"
        for body, prints in ([{"product_id": product["id"], "good": 1}], 3), ([], 2):
            assert (await async_client.put(split, json=body)).status_code == 200
            assert (await async_client.get(url)).json()["totals"]["prints"] == prints

    async def test_personal_part_of_a_mixed_plate(self, async_client: AsyncClient):
        """85 g costing 1.748, of which 17 g (a fifth) were for the owners."""
        product = await self._seed(async_client)
        url = f"{API}/dashboard?first=2026-12&last=2026-12"
        before = (await async_client.get(url)).json()["totals"]
        mixed = await _manual_print(async_client, started_at="2026-12-07T10:00:00+00:00")
        split = f"{API}/prints/{mixed['id']}/allocations"
        body = [{"product_id": product["id"], "good": 1}]
        for too_much in ("85", "-1"):
            assert (await async_client.put(f"{split}?personal_grams={too_much}", json=body)).status_code == 422
        out = (await async_client.put(f"{split}?personal_grams=17", json=body)).json()
        assert (out["personal_grams"], out["personal_cost"]) == ("17.0000", "0.3496")
        assert out["allocations"][0]["cost_share"] == "1.3984"
        after = (await async_client.get(url)).json()["totals"]
        assert (after["personal_grams"], after["personal_cost"]) == ("17.0000", "0.35")
        assert (before["filament_grams"], after["filament_grams"]) == ("170.0000", "238.0000")
        assert (before["production_cost"], after["production_cost"]) == ("1.75", "3.15")  # 1.748 + 1.3984
        # Without the split, all of it is personal; assigned again, none is.
        assert (await async_client.put(split, json=[])).json()["personal_grams"] == "85.0000"
        assert (await async_client.put(split, json=body)).json()["personal_grams"] == "0.0000"

    async def test_balance_is_sales_minus_what_was_paid(self, async_client: AsyncClient):
        product = await self._seed(async_client)
        before = (await async_client.get(f"{API}/products/{product['id']}")).json()["cost"]
        # The first and last day of the month count in it; the day after does not.
        for day, amount in [("2026-12-01", "1"), ("2026-12-31", "0.50"), ("2027-01-01", "100")]:
            body = {"name": "Boquilla", "amount": amount, "spent_on": day}
            assert (await async_client.post(f"{API}/expenses", json=body)).status_code == 201
        body = (await async_client.get(f"{API}/dashboard?first=2026-12&last=2026-12")).json()
        assert body["totals"]["purchases"] == "1.50"
        assert body["totals"]["gross_profit"] == "4.39"
        assert body["totals"]["net_profit"] == "4.20"  # 5.70 - 1.50
        assert (await async_client.get(f"{API}/products/{product['id']}")).json()["cost"] == before
        raw = (await async_client.get(f"{API}/export/expenses.csv?first=2026-12&last=2026-12")).content
        assert raw.decode("utf-8-sig").splitlines()[1:] == [
            "1;2026-12-01;other;Boquilla;;1,00;",
            "2;2026-12-31;other;Boquilla;;0,50;",
        ]

    async def test_period_validation(self, async_client: AsyncClient):
        for query in ["first=2026-13&last=2026-12", "first=2026-12&last=2026-01", "first=2000-01&last=2026-12"]:
            assert (await async_client.get(f"{API}/dashboard?{query}")).status_code == 422, query
        default = (await async_client.get(f"{API}/dashboard")).json()
        assert len(default["months"]) == 12

    async def test_csv_excel_style(self, async_client: AsyncClient, monkeypatch):
        monkeypatch.setenv("FORK_TIMEZONE", "Europe/Madrid")
        await self._seed(async_client)
        resp = await async_client.get(f"{API}/export/sales.csv?first=2026-12&last=2026-12")
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/csv")
        assert 'filename="bambuddy-sales-2026-12-2026-12.csv"' in resp.headers["content-disposition"]
        raw = resp.content
        assert raw.startswith(b"\xef\xbb\xbf")
        lines = raw.decode("utf-8-sig").splitlines()
        assert lines[0].startswith("id;sold_at;product;")
        row = lines[1].split(";")
        assert row[1] == "2026-12-01 00:30"  # local time
        assert row[2] == "Dragón" and row[4] == "Venta física"
        assert row[8] == "5,70"  # revenue, decimal comma

    async def test_csv_standard_style_and_datasets(self, async_client: AsyncClient):
        await self._seed(async_client)
        for dataset in ["monthly", "prints", "sales", "expenses", "products", "stock"]:
            resp = await async_client.get(f"{API}/export/{dataset}.csv?first=2026-10&last=2026-12&style=standard")
            assert resp.status_code == 200, dataset
            assert not resp.content.startswith(b"\xef\xbb\xbf")
            assert "," in resp.text.splitlines()[0]
        stock = (await async_client.get(f"{API}/export/stock.csv?style=standard")).text.splitlines()
        assert stock[1].split(",")[3:7] == ["4", "3", "0", "1"]
        prints = (await async_client.get(f"{API}/export/prints.csv?first=2026-10&last=2026-12&style=standard")).text
        assert len(prints.splitlines()) == 4  # header + 3 prints
        assert (await async_client.get(f"{API}/export/secrets.csv")).status_code == 404
