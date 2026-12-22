"""Cost and price engine: hand-checked cases and randomised invariants."""

import random
from decimal import Decimal as D

import pytest

from backend.app.business import costing as c
from backend.app.business.money import Money, quantize_cents, to_decimal

RATES = c.Rates(
    filament_eur_per_kg=D("20"),
    energy_eur_per_kwh=D("0.20"),
    printer_power_kw=D("0.12"),
    machine_eur_per_hour=D("0.30"),
    labour_eur_per_hour=D("15"),
    price_multiplier=D("2.5"),
    rounding_rule=c.RoundingRule.END_90,
)


class TestMoney:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [(0.1, D("0.1")), ("19,99", D("19.99")), (" 3 ", D("3")), (D("1.23456"), D("1.23456")), (7, D("7"))],
    )
    def test_to_decimal(self, raw, expected):
        assert to_decimal(raw) == expected

    @pytest.mark.parametrize("raw", ["abc", "nan", "inf", float("nan")])
    def test_to_decimal_rejects(self, raw):
        with pytest.raises(ValueError):
            to_decimal(raw)

    def test_to_decimal_rejects_bool(self):
        with pytest.raises(TypeError):
            to_decimal(True)

    def test_money_round_trip(self):
        t = Money()
        for value in [D("0"), D("0.0001"), D("12.3456"), D("-4.5"), D("99999999.9999")]:
            assert t.process_result_value(t.process_bind_param(value, None), None) == value

    def test_money_stores_scaled_integer_and_rounds_half_up(self):
        t = Money()
        assert t.process_bind_param(D("1.23455"), None) == 12346
        assert t.process_bind_param("0.00004", None) == 0
        assert t.process_bind_param(None, None) is None

    def test_cents_round_half_up(self):
        assert quantize_cents(D("2.345")) == D("2.35")
        assert quantize_cents(D("2.344999")) == D("2.34")
        assert quantize_cents(D("-2.345")) == D("-2.35")


class TestPlateCost:
    def test_hand_calculated_single_filament(self):
        # 85 g at 20 EUR/kg = 1.70; 2 h at 0.12 kW = 0.24 kWh x 0.20 = 0.048; 2 h x 0.30 = 0.60
        cost = c.plate_cost([c.FilamentUse(D("85"), D("20"))], 7200, None, RATES)
        assert cost.filament == D("1.7000")
        assert cost.energy == D("0.0480")
        assert cost.machine == D("0.6000")
        assert cost.total == D("2.3480")

    def test_multi_filament_and_measured_energy(self):
        uses = [c.FilamentUse(D("120.5"), D("22.99")), c.FilamentUse(D("3.2"), D("35"))]
        # 0.1205 x 22.99 = 2.770295 ; 0.0032 x 35 = 0.112 -> 2.882295 -> 2.8823
        cost = c.plate_cost(uses, 5400, D("0.31"), RATES)
        assert cost.filament == D("2.8823")
        assert cost.energy == D("0.0620")  # measured 0.31 kWh x 0.20
        assert cost.machine == D("0.4500")  # 1.5 h x 0.30

    def test_zero_duration(self):
        cost = c.plate_cost([], 0, None, RATES)
        assert cost.total == D("0")

    def test_negative_duration_rejected(self):
        with pytest.raises(ValueError):
            c.plate_cost([], -1, None, RATES)


class TestSplit:
    def test_proportional_by_grams(self):
        assert c.split_amount(D("10"), [D("60"), D("40")]) == [D("6.0000"), D("4.0000")]

    def test_remainder_goes_to_largest_share(self):
        shares = c.split_amount(D("1"), [D("1"), D("1"), D("1")])
        assert sum(shares) == D("1")
        assert shares == [D("0.3334"), D("0.3333"), D("0.3333")]

    def test_zero_weights_split_evenly(self):
        assert c.split_amount(D("3"), [D("0"), D("0")]) == [D("1.5000"), D("1.5000")]

    def test_empty(self):
        assert c.split_amount(D("3"), []) == []

    def test_negative_weight_rejected(self):
        with pytest.raises(ValueError):
            c.split_amount(D("3"), [D("-1"), D("2")])

    def test_randomised_shares_always_sum_to_total(self):
        rng = random.Random(20261221)
        for _ in range(2000):
            total = D(rng.randint(0, 10_000_000)) / 10_000
            weights = [D(rng.randint(0, 50_000)) / 100 for _ in range(rng.randint(1, 8))]
            shares = c.split_amount(total, weights)
            assert sum(shares) == total
            assert all(s >= 0 for s in shares)
            if sum(weights) > 0:
                for s, w in zip(shares, weights, strict=True):
                    exact = total * w / sum(weights)
                    assert abs(s - exact) <= D("0.0001") * len(weights)


class TestAllocationWeights:
    def test_reference_grams_times_pieces(self):
        items = [
            c.AllocationInput(good=4, rejected=1, reference_grams_per_piece=D("20")),
            c.AllocationInput(good=2, rejected=0, reference_grams_per_piece=D("50")),
        ]
        assert c.allocation_weights(items) == [D("100"), D("100")]

    def test_override_wins(self):
        items = [
            c.AllocationInput(good=4, rejected=0, reference_grams_per_piece=D("20"), grams_override=D("30")),
            c.AllocationInput(good=2, rejected=0, reference_grams_per_piece=D("50")),
        ]
        assert c.allocation_weights(items) == [D("30"), D("100")]

    def test_missing_reference_falls_back_to_piece_count(self):
        items = [
            c.AllocationInput(good=3, rejected=0, reference_grams_per_piece=None),
            c.AllocationInput(good=1, rejected=0, reference_grams_per_piece=D("50")),
        ]
        assert c.allocation_weights(items) == [D("3"), D("1")]


class TestPieceCost:
    def test_rejected_pieces_raise_good_piece_cost(self):
        # plate share 2.00 for 4 good + 1 rejected -> 0.50 per good piece
        assert c.unit_production_cost(D("2"), 4) == D("0.5000")

    def test_no_good_pieces(self):
        assert c.unit_production_cost(D("2"), 0) is None

    def test_full_piece_cost(self):
        # 0.50 production + 10 min at 15 EUR/h (2.50) + 0.80 extras
        assert c.piece_cost(D("0.5"), D("10"), D("0.80"), RATES) == D("3.8000")


class TestRounding:
    @pytest.mark.parametrize(
        ("amount", "rule", "expected"),
        [
            ("9.494", c.RoundingRule.NONE, "9.49"),
            ("9.495", c.RoundingRule.NONE, "9.50"),
            ("9.01", c.RoundingRule.UP_0_50, "9.50"),
            ("9.50", c.RoundingRule.UP_0_50, "9.50"),
            ("9.5001", c.RoundingRule.UP_0_50, "10.00"),
            ("9.00", c.RoundingRule.UP_1, "9.00"),
            ("9.001", c.RoundingRule.UP_1, "10.00"),
            ("9.20", c.RoundingRule.END_90, "9.90"),
            ("9.90", c.RoundingRule.END_90, "9.90"),
            ("9.91", c.RoundingRule.END_90, "10.90"),
            ("0.10", c.RoundingRule.END_90, "0.90"),
            ("9.96", c.RoundingRule.END_95, "10.95"),
            ("9.95", c.RoundingRule.END_95, "9.95"),
            ("0", c.RoundingRule.UP_1, "0.00"),
        ],
    )
    def test_rules(self, amount, rule, expected):
        assert c.apply_rounding(D(amount), rule) == D(expected)

    def test_rounding_never_lowers_price(self):
        rng = random.Random(7)
        for _ in range(2000):
            amount = D(rng.randint(0, 10_000_000)) / 10_000
            for rule in c.RoundingRule:
                rounded = c.apply_rounding(amount, rule)
                if rule == c.RoundingRule.NONE:
                    assert abs(rounded - amount) <= D("0.005")
                else:
                    assert rounded >= amount
                    assert rounded - amount < D("1.00")

    def test_negative_rejected(self):
        with pytest.raises(ValueError):
            c.apply_rounding(D("-1"), c.RoundingRule.NONE)


class TestPrice:
    def test_suggested_price_and_margin(self):
        result = c.price_for(D("3.80"), D("2.5"), c.RoundingRule.END_90)
        assert result.suggested == D("9.90")  # 9.50 -> 9.90
        assert result.price == D("9.90")
        assert result.margin == D("6.10")
        assert result.margin_pct == D("61.6")
        assert not result.is_override

    def test_manual_price_override(self):
        result = c.price_for(D("3.80"), D("2.5"), c.RoundingRule.END_90, manual_price=D("8"))
        assert result.price == D("8.00")
        assert result.margin == D("4.20")
        assert result.margin_pct == D("52.5")
        assert result.is_override

    def test_loss_shows_negative_margin(self):
        result = c.price_for(D("5"), D("1"), c.RoundingRule.NONE, manual_price=D("4"))
        assert result.margin == D("-1.00")
        assert result.margin_pct == D("-25.0")

    def test_zero_price_has_no_margin_pct(self):
        assert c.price_for(D("0"), D("2"), c.RoundingRule.NONE).margin_pct is None

    def test_bad_multiplier(self):
        with pytest.raises(ValueError):
            c.price_for(D("1"), D("0"), c.RoundingRule.NONE)


class TestQuote:
    def test_hand_calculated_quote(self):
        q = c.QuoteInput(
            grams_per_plate=D("85"),
            eur_per_kg=None,
            print_seconds_per_plate=7200,
            pieces_per_plate=4,
            quantity=10,
            labour_minutes_per_piece=D("10"),
            extras_per_piece=D("0.80"),
        )
        result = c.quote(q, RATES)
        assert result.plates == 3
        assert result.plate.total == D("2.3480")
        # 2.348 / 4 = 0.587 + 2.50 labour + 0.80 extras = 3.887
        assert result.unit_cost == D("3.8870")
        # 3.887 x 2.5 = 9.7175 -> next .90 = 9.90
        assert result.unit_price.price == D("9.90")
        assert result.total_cost == D("38.87")
        assert result.total_price == D("99.00")

    def test_quote_overrides(self):
        q = c.QuoteInput(
            grams_per_plate=D("100"),
            eur_per_kg=D("30"),
            print_seconds_per_plate=0,
            pieces_per_plate=1,
            quantity=1,
            labour_minutes_per_piece=D("0"),
            extras_per_piece=D("0"),
            multiplier=D("3"),
            rounding_rule=c.RoundingRule.NONE,
        )
        result = c.quote(q, RATES)
        assert result.unit_cost == D("3.0000")
        assert result.unit_price.price == D("9.00")

    def test_quote_matches_real_print_formulas(self):
        q = c.QuoteInput(D("85"), None, 7200, 4, 4, D("10"), D("0.80"))
        quoted = c.quote(q, RATES)
        plate = c.plate_cost([c.FilamentUse(D("85"), RATES.filament_eur_per_kg)], 7200, None, RATES)
        share = c.split_amount(plate.total, [D("1")])[0]
        real = c.piece_cost(c.unit_production_cost(share, 4), D("10"), D("0.80"), RATES)
        assert quoted.unit_cost == real

    @pytest.mark.parametrize(("pieces", "qty"), [(0, 1), (1, 0)])
    def test_quote_rejects_non_positive(self, pieces, qty):
        with pytest.raises(ValueError):
            c.quote(c.QuoteInput(D("1"), None, 1, pieces, qty, D("0"), D("0")), RATES)


class TestSaleAmounts:
    def test_physical_sale_without_fee(self):
        # 3 x 7.90 = 23.70; cost 3 x 3.087 = 9.261; profit 23.70 - 9.261 = 14.439 -> 14.44
        r = c.sale_amounts(3, D("7.90"), D("3.087"))
        assert (r.revenue, r.cost, r.fee, r.profit) == (D("23.70"), D("9.2610"), D("0.00"), D("14.44"))
        assert r.margin_pct == D("60.9")  # 14.44 / 23.70 = 60.93 %

    def test_percentage_and_fixed_fee(self):
        # 2 x 9.90 = 19.80; fee 10 % = 1.98 + 0.35 = 2.33; cost 6.174; profit 11.296 -> 11.30
        r = c.sale_amounts(2, D("9.90"), D("3.087"), D("10"), D("0.35"))
        assert (r.revenue, r.fee, r.profit) == (D("19.80"), D("2.33"), D("11.30"))

    def test_fee_rounds_half_up_to_the_cent(self):
        # 1 x 4.95 x 2.9 % = 0.14355 -> 0.14
        assert c.sale_amounts(1, D("4.95"), None, D("2.9")).fee == D("0.14")
        # 1 x 5.00 x 2.5 % = 0.125 -> 0.13
        assert c.sale_amounts(1, D("5.00"), None, D("2.5")).fee == D("0.13")

    def test_unknown_cost_gives_no_profit(self):
        r = c.sale_amounts(1, D("5"), None)
        assert r.cost is None and r.profit is None and r.margin_pct is None
        assert r.revenue == D("5.00")

    def test_free_sale_and_loss(self):
        r = c.sale_amounts(1, D("0"), D("2"))
        assert (r.revenue, r.profit, r.margin_pct) == (D("0.00"), D("-2.00"), None)
        loss = c.sale_amounts(2, D("1.50"), D("2"))
        assert loss.profit == D("-1.00") and loss.margin_pct == D("-33.3")

    @pytest.mark.parametrize(
        "args",
        [(0, D("1"), None), (-1, D("1"), None), (1, D("-1"), None), (1, D("1"), D("-1")), (1, D("1"), None, D("-1"))],
    )
    def test_rejects_bad_input(self, args):
        with pytest.raises(ValueError):
            c.sale_amounts(*args)

    def test_random_sales_add_up(self):
        rng = random.Random(20261222)
        for _ in range(2000):
            qty = rng.randint(1, 50)
            price = D(rng.randint(0, 5000)) / 100
            cost = D(rng.randint(0, 50000)) / 10000
            pct = D(rng.randint(0, 300)) / 10
            fixed = D(rng.randint(0, 100)) / 100
            r = c.sale_amounts(qty, price, cost, pct, fixed)
            assert r.revenue == quantize_cents(price * qty)
            assert r.fee >= 0 and r.fee == r.fee.quantize(D("0.01"))
            assert abs(r.revenue - r.fee - r.cost - r.profit) <= D("0.005")
