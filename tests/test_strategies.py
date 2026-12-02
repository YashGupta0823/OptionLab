"""Tests for backend.quant.strategies.

Written before the implementation (test-driven). Expected values are derived
by hand from the payoff definitions, or from the already-tested
Black-Scholes engine, never from the strategy code under test.

Conventions under test:
    * leg premiums and strikes are per share;
    * position totals (P&L, net premium, max profit/loss, Greeks) are in
      dollars for the whole position: per-share value x quantity x multiplier;
    * net_premium uses the cash-flow sign: > 0 credit received, < 0 debit paid;
    * max_loss is the lowest P&L (a negative number for a loss).
"""

import json
import math
import pathlib
import subprocess
import sys

import numpy as np
import pytest

from backend.quant.black_scholes import Greeks, bs_greeks, call_price, put_price
from backend.quant.strategies import (
    PRESET_NAMES,
    Breakevens,
    OptionLeg,
    Strategy,
    StrategySummary,
    bear_put_spread,
    build_preset,
    bull_call_spread,
    expiry_pnl,
    expiry_pnl_by_leg,
    find_breakevens,
    iron_condor,
    long_call,
    long_put,
    long_straddle,
    long_strangle,
    mark_to_market_pnl,
    mark_to_market_pnl_by_leg,
    max_profit_and_loss,
    net_premium,
    position_greeks,
    position_value,
    priced_leg,
    summarize,
)

# Market inputs used for the presets (SPEC.md §6.2 example)
S0, T0, R0, VOL0 = 100.0, 0.25, 0.05, 0.20
MARKET = dict(S=S0, T=T0, r=R0, sigma=VOL0)
GREEK_NAMES = ("delta", "gamma", "theta", "vega", "rho")


def single(option_type, position, strike, premium, quantity=1, multiplier=100):
    return Strategy([OptionLeg(option_type, position, strike, premium, quantity)], multiplier)


# ---------------------------------------------------------------------------
# 1. Leg and strategy representation, validation
# ---------------------------------------------------------------------------

class TestValidation:
    def test_valid_leg_is_stored_as_given(self):
        leg = OptionLeg("put", "short", 95, 2.5, quantity=3)
        assert (leg.option_type, leg.position, leg.strike, leg.premium, leg.quantity) == (
            "put", "short", 95.0, 2.5, 3,
        )
        assert leg.sign == -1
        assert OptionLeg("call", "long", 100, 1.0).sign == 1

    def test_legs_are_immutable(self):
        leg = OptionLeg("call", "long", 100, 5.0)
        with pytest.raises(AttributeError):
            leg.premium = 6.0

    @pytest.mark.parametrize(
        "kwargs, field",
        [
            (dict(option_type="CALL"), "option_type"),
            (dict(option_type="stock"), "option_type"),
            (dict(position="buy"), "position"),
            (dict(position=None), "position"),
            (dict(strike=0), "strike"),
            (dict(strike=-100), "strike"),
            (dict(strike=float("nan")), "strike"),
            (dict(strike=float("inf")), "strike"),
            (dict(strike="100"), "strike"),
            (dict(premium=-0.01), "premium"),
            (dict(premium=float("nan")), "premium"),
            (dict(premium=float("inf")), "premium"),
            (dict(premium=None), "premium"),
            (dict(quantity=0), "quantity"),
            (dict(quantity=-1), "quantity"),
            (dict(quantity=1.5), "quantity"),
            (dict(quantity=True), "quantity"),
        ],
    )
    def test_invalid_leg_raises_value_error_naming_the_field(self, kwargs, field):
        args = dict(option_type="call", position="long", strike=100, premium=5.0, quantity=1)
        args.update(kwargs)
        with pytest.raises(ValueError, match=field):
            OptionLeg(**args)

    def test_zero_premium_is_allowed(self):
        assert OptionLeg("call", "long", 100, 0.0).premium == 0.0

    def test_numpy_integer_quantity_is_accepted(self):
        assert OptionLeg("call", "long", 100, 1.0, quantity=np.int64(2)).quantity == 2

    def test_strategy_requires_at_least_one_leg(self):
        with pytest.raises(ValueError, match="leg"):
            Strategy([])

    def test_strategy_rejects_non_leg_items(self):
        with pytest.raises(ValueError, match="OptionLeg"):
            Strategy([{"option_type": "call"}])

    @pytest.mark.parametrize("multiplier", [0, -100, float("nan"), float("inf")])
    def test_invalid_multiplier(self, multiplier):
        with pytest.raises(ValueError, match="multiplier"):
            Strategy([OptionLeg("call", "long", 100, 5.0)], multiplier=multiplier)

    def test_strategy_legs_are_an_immutable_tuple(self):
        legs = [OptionLeg("call", "long", 100, 5.0)]
        strategy = Strategy(legs)
        legs.append(OptionLeg("put", "long", 100, 5.0))  # caller's list changes...
        assert len(strategy.legs) == 1                    # ...the strategy does not
        assert isinstance(strategy.legs, tuple)

    @pytest.mark.parametrize("spot", [-1.0, float("nan"), float("inf"), np.array([90.0, -5.0])])
    def test_invalid_spot_rejected(self, spot):
        strategy = single("call", "long", 100, 5.0)
        with pytest.raises(ValueError, match="spot"):
            expiry_pnl(strategy, spot)

    def test_priced_leg_rejects_invalid_market_inputs(self):
        with pytest.raises(ValueError, match="sigma"):
            priced_leg("call", "long", 100, S=100, T=0.5, r=0.05, sigma=-0.2)


# ---------------------------------------------------------------------------
# 2. Position signs and premium accounting (guards against reversed
#    long/short and double-counted premiums)
# ---------------------------------------------------------------------------

class TestSignsAndPremiums:
    def test_long_call_pnl_at_expiry(self):
        s = single("call", "long", 100, 5.0)
        # (payoff - premium) x 100: below strike lose the premium once, not twice
        assert expiry_pnl(s, 80) == pytest.approx(-500.0)
        assert expiry_pnl(s, 100) == pytest.approx(-500.0)
        assert expiry_pnl(s, 105) == pytest.approx(0.0)
        assert expiry_pnl(s, 120) == pytest.approx(1500.0)

    def test_short_call_is_exact_mirror_of_long_call(self):
        long_ = single("call", "long", 100, 5.0)
        short = single("call", "short", 100, 5.0)
        spots = np.linspace(50, 150, 41)
        np.testing.assert_allclose(expiry_pnl(short, spots), -expiry_pnl(long_, spots))
        assert expiry_pnl(short, 80) == pytest.approx(500.0)  # keeps the premium
        assert expiry_pnl(short, 120) == pytest.approx(-1500.0)

    def test_long_and_short_put_signs(self):
        assert expiry_pnl(single("put", "long", 100, 4.0), 90) == pytest.approx(600.0)
        assert expiry_pnl(single("put", "short", 100, 4.0), 90) == pytest.approx(-600.0)
        assert expiry_pnl(single("put", "short", 100, 4.0), 110) == pytest.approx(400.0)

    def test_net_premium_sign_convention(self):
        assert net_premium(single("call", "long", 100, 5.0)) == pytest.approx(-500.0)  # debit
        assert net_premium(single("call", "short", 100, 5.0)) == pytest.approx(500.0)  # credit

    def test_net_premium_sums_signed_legs(self):
        s = Strategy([
            OptionLeg("call", "long", 95, 7.0, quantity=2),
            OptionLeg("call", "short", 105, 2.0, quantity=1),
        ], multiplier=100)
        assert net_premium(s) == pytest.approx((-2 * 7.0 + 1 * 2.0) * 100)

    def test_expiry_pnl_equals_payoff_plus_net_premium(self):
        # Premium counted exactly once: total P&L = signed payoff + net premium
        s = build_preset("iron_condor", **MARKET)
        spots = np.linspace(60, 140, 81)
        signed_payoff = sum(
            leg.sign * leg.quantity * s.multiplier
            * (np.maximum(spots - leg.strike, 0) if leg.option_type == "call"
               else np.maximum(leg.strike - spots, 0))
            for leg in s.legs
        )
        np.testing.assert_allclose(expiry_pnl(s, spots), signed_payoff + net_premium(s), atol=1e-9)

    def test_mark_to_market_is_zero_at_entry_with_model_premiums(self):
        # Premiums equal the model value at entry, so P&L must start at zero.
        for name in PRESET_NAMES:
            s = build_preset(name, **MARKET)
            assert mark_to_market_pnl(s, S0, T0, R0, VOL0) == pytest.approx(0.0, abs=1e-9), name

    def test_theoretical_value_is_separate_from_pnl(self):
        # Paid 3.00 for a call the model values at a different price
        s = single("call", "long", 100, 3.0)
        model = call_price(S0, 100, T0, R0, VOL0)
        assert position_value(s, S0, T0, R0, VOL0) == pytest.approx(model * 100)
        assert mark_to_market_pnl(s, S0, T0, R0, VOL0) == pytest.approx((model - 3.0) * 100)

    def test_short_position_value_is_negative(self):
        s = single("put", "short", 100, 3.0)
        assert position_value(s, S0, T0, R0, VOL0) == pytest.approx(
            -put_price(S0, 100, T0, R0, VOL0) * 100
        )

    def test_evaluating_scenarios_never_changes_entry_premiums(self):
        s = build_preset("long_straddle", **MARKET)
        premiums_before = [leg.premium for leg in s.legs]
        net_before = net_premium(s)
        mark_to_market_pnl(s, np.linspace(50, 150, 11), 0.1, 0.01, 0.5)
        position_greeks(s, 120, 0.05, 0.03, 0.4)
        summarize(s)
        assert [leg.premium for leg in s.legs] == premiums_before
        assert net_premium(s) == net_before
        # A different scenario volatility must change the P&L (premiums are fixed)
        assert mark_to_market_pnl(s, S0, T0, R0, 0.4) > 0

    def test_mark_to_market_at_expiry_equals_expiry_pnl(self):
        s = build_preset("iron_condor", **MARKET)
        spots = np.linspace(70, 130, 61)
        np.testing.assert_allclose(
            mark_to_market_pnl(s, spots, 0.0, R0, VOL0), expiry_pnl(s, spots), atol=1e-9
        )


# ---------------------------------------------------------------------------
# 3. Contract multiplier and quantity
# ---------------------------------------------------------------------------

class TestMultiplierAndQuantity:
    def test_multiplier_one_gives_per_share_values(self):
        s = single("call", "long", 100, 5.0, multiplier=1)
        assert expiry_pnl(s, 120) == pytest.approx(15.0)
        assert net_premium(s) == pytest.approx(-5.0)

    @pytest.mark.parametrize("name", PRESET_NAMES)
    def test_totals_scale_linearly_with_multiplier(self, name):
        per_share = build_preset(name, **MARKET, multiplier=1)
        per_contract = build_preset(name, **MARKET, multiplier=100)
        spots = np.linspace(60, 140, 17)
        np.testing.assert_allclose(expiry_pnl(per_contract, spots), 100 * expiry_pnl(per_share, spots))
        assert net_premium(per_contract) == pytest.approx(100 * net_premium(per_share))
        g1 = position_greeks(per_share, S0, T0, R0, VOL0)
        g100 = position_greeks(per_contract, S0, T0, R0, VOL0)
        for name_ in GREEK_NAMES:
            assert getattr(g100, name_) == pytest.approx(100 * getattr(g1, name_))
        a, b = summarize(per_share), summarize(per_contract)
        for x, y in [(a.max_profit, b.max_profit), (a.max_loss, b.max_loss)]:
            assert y == x * 100 if math.isinf(x) else y == pytest.approx(100 * x)
        # Breakevens are prices per share, so they must NOT scale
        assert b.breakevens == pytest.approx(a.breakevens)

    def test_quantity_scales_totals_but_not_breakevens(self):
        one = build_preset("bull_call_spread", **MARKET, quantity=1)
        five = build_preset("bull_call_spread", **MARKET, quantity=5)
        assert expiry_pnl(five, 110) == pytest.approx(5 * expiry_pnl(one, 110))
        assert summarize(five).max_loss == pytest.approx(5 * summarize(one).max_loss)
        assert summarize(five).breakevens == pytest.approx(summarize(one).breakevens)


# ---------------------------------------------------------------------------
# 4. Presets: known analytical results (per share, multiplier = 1)
# ---------------------------------------------------------------------------

def C(K):
    return call_price(S0, K, T0, R0, VOL0)


def P(K):
    return put_price(S0, K, T0, R0, VOL0)


class TestPresets:
    def test_long_call(self):
        s = long_call(**MARKET, strike=100, multiplier=1)
        prem = C(100)
        summary = summarize(s)
        assert summary.net_premium == pytest.approx(-prem)
        assert summary.max_loss == pytest.approx(-prem)
        assert summary.max_profit == math.inf
        assert summary.breakevens == pytest.approx([100 + prem])

    def test_long_put(self):
        s = long_put(**MARKET, strike=100, multiplier=1)
        prem = P(100)
        summary = summarize(s)
        assert summary.max_loss == pytest.approx(-prem)
        assert summary.max_profit == pytest.approx(100 - prem)  # reached at S = 0, finite
        assert summary.breakevens == pytest.approx([100 - prem])

    def test_bull_call_spread_matches_spec_example(self):
        s = bull_call_spread(**MARKET, lower_strike=95, upper_strike=105, multiplier=1)
        debit = C(95) - C(105)
        summary = summarize(s)
        assert summary.net_premium == pytest.approx(-debit)
        assert summary.net_premium == pytest.approx(-5.24, abs=0.005)       # SPEC §6.2
        assert summary.max_profit == pytest.approx((105 - 95) - debit)
        assert summary.max_profit == pytest.approx(4.76, abs=0.005)
        assert summary.max_loss == pytest.approx(-debit)
        assert summary.breakevens == pytest.approx([95 + debit])
        assert summary.breakevens[0] == pytest.approx(100.24, abs=0.005)
        assert [(l.option_type, l.position, l.strike) for l in s.legs] == [
            ("call", "long", 95), ("call", "short", 105)
        ]

    def test_bear_put_spread(self):
        s = bear_put_spread(**MARKET, lower_strike=95, upper_strike=105, multiplier=1)
        debit = P(105) - P(95)
        summary = summarize(s)
        assert summary.net_premium == pytest.approx(-debit)
        assert summary.max_profit == pytest.approx(10 - debit)
        assert summary.max_loss == pytest.approx(-debit)
        assert summary.breakevens == pytest.approx([105 - debit])
        assert [(l.option_type, l.position, l.strike) for l in s.legs] == [
            ("put", "long", 105), ("put", "short", 95)
        ]

    def test_long_straddle(self):
        s = long_straddle(**MARKET, strike=100, multiplier=1)
        total = C(100) + P(100)
        summary = summarize(s)
        assert summary.max_loss == pytest.approx(-total)
        assert summary.max_profit == math.inf
        assert summary.breakevens == pytest.approx([100 - total, 100 + total])

    def test_long_strangle(self):
        s = long_strangle(**MARKET, put_strike=95, call_strike=105, multiplier=1)
        total = P(95) + C(105)
        summary = summarize(s)
        assert summary.max_loss == pytest.approx(-total)
        assert summary.max_profit == math.inf
        assert summary.breakevens == pytest.approx([95 - total, 105 + total])
        assert expiry_pnl(s, 100) == pytest.approx(-total)  # flat between the strikes

    def test_iron_condor(self):
        s = iron_condor(**MARKET, long_put_strike=90, short_put_strike=95,
                        short_call_strike=105, long_call_strike=110, multiplier=1)
        credit = P(95) - P(90) + C(105) - C(110)
        summary = summarize(s)
        assert credit > 0
        assert summary.net_premium == pytest.approx(credit)
        assert summary.max_profit == pytest.approx(credit)
        assert summary.max_loss == pytest.approx(-(5 - credit))
        assert summary.breakevens == pytest.approx([95 - credit, 105 + credit])
        assert [(l.option_type, l.position) for l in s.legs] == [
            ("put", "long"), ("put", "short"), ("call", "short"), ("call", "long")
        ]

    def test_default_strikes_from_width(self):
        s = build_preset("iron_condor", **MARKET, width=0.05)
        assert [leg.strike for leg in s.legs] == [90, 95, 105, 110]
        s = build_preset("bull_call_spread", **MARKET, width=0.10)
        assert [leg.strike for leg in s.legs] == [90, 110]
        assert [leg.strike for leg in build_preset("long_straddle", **MARKET).legs] == [100, 100]

    def test_build_preset_matches_direct_constructor(self):
        a = build_preset("long_strangle", **MARKET, width=0.05, quantity=2, multiplier=10)
        b = long_strangle(**MARKET, put_strike=95, call_strike=105, quantity=2, multiplier=10)
        assert a.legs == b.legs and a.multiplier == b.multiplier

    def test_every_preset_is_available(self):
        assert set(PRESET_NAMES) == {
            "long_call", "long_put", "bull_call_spread", "bear_put_spread",
            "long_straddle", "long_strangle", "iron_condor",
        }
        for name in PRESET_NAMES:
            assert isinstance(build_preset(name, **MARKET), Strategy)

    def test_unknown_preset(self):
        with pytest.raises(ValueError, match="preset"):
            build_preset("butterfly", **MARKET)

    @pytest.mark.parametrize("width", [0, -0.05, 0.5, float("nan")])
    def test_invalid_width(self, width):
        with pytest.raises(ValueError, match="width"):
            build_preset("iron_condor", **MARKET, width=width)

    @pytest.mark.parametrize(
        "builder, strikes",
        [
            (bull_call_spread, dict(lower_strike=105, upper_strike=95)),
            (bull_call_spread, dict(lower_strike=100, upper_strike=100)),
            (bear_put_spread, dict(lower_strike=105, upper_strike=95)),
            (long_strangle, dict(put_strike=105, call_strike=95)),
            (iron_condor, dict(long_put_strike=95, short_put_strike=90,
                               short_call_strike=105, long_call_strike=110)),
            (iron_condor, dict(long_put_strike=90, short_put_strike=105,
                               short_call_strike=95, long_call_strike=110)),
        ],
    )
    def test_preset_rejects_misordered_strikes(self, builder, strikes):
        with pytest.raises(ValueError, match="strike"):
            builder(**MARKET, **strikes)


# ---------------------------------------------------------------------------
# 5. Max profit / loss: bounded and unbounded, never from a grid
# ---------------------------------------------------------------------------

class TestMaxProfitLoss:
    def test_short_call_has_unlimited_loss(self):
        max_profit, max_loss = max_profit_and_loss(single("call", "short", 100, 5.0))
        assert max_profit == pytest.approx(500.0)
        assert max_loss == -math.inf

    def test_short_put_loss_is_bounded_at_zero_spot(self):
        max_profit, max_loss = max_profit_and_loss(single("put", "short", 100, 5.0))
        assert max_profit == pytest.approx(500.0)
        assert max_loss == pytest.approx(-(100 - 5.0) * 100)

    def test_ratio_spread_tail_is_detected_beyond_any_plot_range(self):
        # Long 1 call @100, short 2 calls @200: profit peaks at 200, then falls
        # without bound. A grid stopping at 1.5 x spot would miss both facts.
        s = Strategy([
            OptionLeg("call", "long", 100, 0.0),
            OptionLeg("call", "short", 200, 0.0, quantity=2),
        ], multiplier=1)
        max_profit, max_loss = max_profit_and_loss(s)
        assert max_profit == pytest.approx(100.0)
        assert max_loss == -math.inf
        assert find_breakevens(s).points == pytest.approx([300.0])

    def test_offsetting_calls_leave_bounded_payoff(self):
        # Long and short call at same strike, net zero slope above the strike
        s = Strategy([OptionLeg("call", "long", 100, 2.0), OptionLeg("call", "short", 100, 2.0)])
        assert max_profit_and_loss(s) == (0.0, 0.0)

    def test_analytic_extremes_bound_a_dense_grid_on_random_strategies(self):
        rng = np.random.default_rng(2024)
        spots = np.concatenate([np.linspace(0, 1000, 20001), [1e5]])
        for _ in range(200):
            legs = [
                OptionLeg(
                    rng.choice(["call", "put"]), rng.choice(["long", "short"]),
                    float(rng.uniform(50, 150)), float(rng.uniform(0, 20)),
                    int(rng.integers(1, 4)),
                )
                for _ in range(int(rng.integers(1, 5)))
            ]
            s = Strategy(legs, multiplier=1)
            max_profit, max_loss = max_profit_and_loss(s)
            grid = expiry_pnl(s, spots)
            assert grid.max() <= max_profit + 1e-9
            assert grid.min() >= max_loss - 1e-9
            # Finite extremes are actually attained (at 0 or a strike)
            nodes = np.array([0.0] + [leg.strike for leg in s.legs])
            if math.isfinite(max_profit):
                assert expiry_pnl(s, nodes).max() == pytest.approx(max_profit)
            if math.isfinite(max_loss):
                assert expiry_pnl(s, nodes).min() == pytest.approx(max_loss)
            # Every reported breakeven really is a zero of the P&L
            for be in find_breakevens(s).points:
                assert expiry_pnl(s, be) == pytest.approx(0.0, abs=1e-8)


# ---------------------------------------------------------------------------
# 6. Breakevens: none, several, at a strike, and ranges
# ---------------------------------------------------------------------------

class TestBreakevens:
    def test_no_breakeven_when_always_losing(self):
        # Long and short the same call, but paid more than received: flat loss
        s = Strategy([OptionLeg("call", "long", 100, 3.0), OptionLeg("call", "short", 100, 1.0)],
                     multiplier=1)
        result = find_breakevens(s)
        assert result.points == [] and result.ranges == []
        assert max_profit_and_loss(s) == pytest.approx((-2.0, -2.0))

    def test_no_breakeven_when_always_profitable(self):
        # Received more than paid for offsetting calls: flat profit everywhere
        s = Strategy([OptionLeg("call", "short", 100, 3.0), OptionLeg("call", "long", 100, 1.0)])
        assert find_breakevens(s) == Breakevens([], [])

    def test_pnl_touching_zero_at_one_point(self):
        # Free straddle: P&L = |S - 100| is 0 only at S = 100 (no sign change)
        s = Strategy([OptionLeg("put", "long", 100, 0.0), OptionLeg("call", "long", 100, 0.0)])
        assert find_breakevens(s) == Breakevens([100.0], [])

    def test_breakeven_exactly_at_a_strike(self):
        # f(105) = 0 with positive slope on both sides
        s = Strategy([OptionLeg("call", "long", 100, 5.0), OptionLeg("call", "long", 105, 0.0)],
                     multiplier=1)
        assert find_breakevens(s) == Breakevens([105.0], [])

    def test_range_of_breakevens_to_infinity(self):
        # Paid 10 for a 100/110 call spread: P&L is exactly 0 for every S >= 110
        s = Strategy([OptionLeg("call", "long", 100, 10.0), OptionLeg("call", "short", 110, 0.0)],
                     multiplier=1)
        result = find_breakevens(s)
        assert result.points == []
        assert result.ranges == [(110.0, math.inf)]

    def test_bounded_range_of_breakevens(self):
        # Free long call: P&L is exactly 0 from S = 0 up to the strike
        s = single("call", "long", 100, 0.0)
        assert find_breakevens(s) == Breakevens([], [(0.0, 100.0)])

    def test_fully_offsetting_position_is_breakeven_everywhere(self):
        s = Strategy([OptionLeg("call", "long", 100, 2.0), OptionLeg("call", "short", 100, 2.0)])
        assert find_breakevens(s) == Breakevens([], [(0.0, math.inf)])

    def test_breakevens_are_sorted(self):
        s = build_preset("iron_condor", **MARKET)
        points = find_breakevens(s).points
        assert points == sorted(points) and len(points) == 2


# ---------------------------------------------------------------------------
# 7. JSON safety of the summary
# ---------------------------------------------------------------------------

class TestSummaryJson:
    def test_summary_fields(self):
        summary = summarize(build_preset("long_straddle", **MARKET))
        assert isinstance(summary, StrategySummary)
        assert summary.max_profit == math.inf

    @pytest.mark.parametrize("name", PRESET_NAMES)
    def test_to_dict_is_strict_json(self, name):
        data = summarize(build_preset(name, **MARKET)).to_dict()
        json.dumps(data, allow_nan=False)  # raises on inf / nan

    def test_unbounded_values_become_null_with_flag(self):
        data = summarize(single("call", "short", 100, 5.0)).to_dict()
        assert data["max_loss"] is None and data["max_loss_unlimited"] is True
        assert data["max_profit"] == pytest.approx(500.0) and data["max_profit_unlimited"] is False

    def test_infinite_breakeven_range_becomes_null(self):
        s = Strategy([OptionLeg("call", "long", 100, 2.0), OptionLeg("call", "short", 100, 2.0)])
        data = summarize(s).to_dict()
        assert data["breakeven_ranges"] == [[0.0, None]]
        json.dumps(data, allow_nan=False)


# ---------------------------------------------------------------------------
# 8. Vectorised calculations
# ---------------------------------------------------------------------------

class TestVectorisation:
    def test_scalar_spot_returns_float(self):
        s = build_preset("bull_call_spread", **MARKET)
        assert type(expiry_pnl(s, 100)) is float
        assert type(mark_to_market_pnl(s, 100, T0, R0, VOL0)) is float
        assert all(type(v) is float for v in position_greeks(s, 100, T0, R0, VOL0))

    @pytest.mark.parametrize("name", PRESET_NAMES)
    def test_array_matches_scalar_loop(self, name):
        s = build_preset(name, **MARKET)
        spots = np.linspace(60, 140, 33)
        vec_exp = expiry_pnl(s, spots)
        vec_mtm = mark_to_market_pnl(s, spots, 0.1, R0, VOL0)
        for i, spot in enumerate(spots):
            assert expiry_pnl(s, spot) == pytest.approx(vec_exp[i], rel=1e-13, abs=1e-10)
            assert mark_to_market_pnl(s, spot, 0.1, R0, VOL0) == pytest.approx(
                vec_mtm[i], rel=1e-13, abs=1e-10)

    def test_by_leg_shape_and_sum(self):
        s = build_preset("iron_condor", **MARKET)
        spots = np.linspace(60, 140, 50)
        by_leg = expiry_pnl_by_leg(s, spots)
        assert by_leg.shape == (4, 50)
        np.testing.assert_allclose(by_leg.sum(axis=0), expiry_pnl(s, spots))
        mtm_by_leg = mark_to_market_pnl_by_leg(s, spots, T0, R0, VOL0)
        assert mtm_by_leg.shape == (4, 50)
        np.testing.assert_allclose(mtm_by_leg.sum(axis=0), mark_to_market_pnl(s, spots, T0, R0, VOL0))

    def test_by_leg_with_scalar_spot(self):
        s = build_preset("iron_condor", **MARKET)
        assert expiry_pnl_by_leg(s, 100).shape == (4,)

    def test_scenario_grid_spot_by_volatility(self):
        s = build_preset("long_straddle", **MARKET)
        spots = np.linspace(80, 120, 21)[:, None]
        vols = np.array([0.1, 0.2, 0.4])
        assert mark_to_market_pnl(s, spots, T0, R0, vols).shape == (21, 3)
        assert position_greeks(s, spots, T0, R0, vols).vega.shape == (21, 3)


# ---------------------------------------------------------------------------
# 9. Aggregate Greeks
# ---------------------------------------------------------------------------

class TestPositionGreeks:
    def test_equal_signed_scaled_sum_of_leg_greeks(self):
        s = Strategy([
            OptionLeg("call", "long", 95, 7.0, quantity=2),
            OptionLeg("put", "short", 100, 3.0, quantity=3),
        ], multiplier=50)
        total = position_greeks(s, S0, T0, R0, VOL0)
        c = bs_greeks(S0, 95, T0, R0, VOL0, "call")
        p = bs_greeks(S0, 100, T0, R0, VOL0, "put")
        assert isinstance(total, Greeks)
        for name in GREEK_NAMES:
            expected = 2 * 50 * getattr(c, name) - 3 * 50 * getattr(p, name)
            assert getattr(total, name) == pytest.approx(expected), name

    def test_short_position_reverses_every_greek(self):
        long_ = position_greeks(single("put", "long", 100, 0.0), S0, T0, R0, VOL0)
        short = position_greeks(single("put", "short", 100, 0.0), S0, T0, R0, VOL0)
        for name in GREEK_NAMES:
            assert getattr(short, name) == pytest.approx(-getattr(long_, name)), name

    def test_long_straddle_greek_signs(self):
        g = position_greeks(build_preset("long_straddle", **MARKET), S0, T0, R0, VOL0)
        assert g.gamma > 0 and g.vega > 0 and g.theta < 0
        assert abs(g.delta) < 0.2 * 100  # roughly delta-neutral at the money

    def test_iron_condor_is_short_volatility(self):
        g = position_greeks(build_preset("iron_condor", **MARKET), S0, T0, R0, VOL0)
        assert g.gamma < 0 and g.vega < 0 and g.theta > 0

    def test_position_delta_matches_finite_difference_of_pnl(self):
        s = build_preset("bull_call_spread", **MARKET)
        h = 0.01
        fd = (mark_to_market_pnl(s, S0 + h, T0, R0, VOL0)
              - mark_to_market_pnl(s, S0 - h, T0, R0, VOL0)) / (2 * h)
        assert position_greeks(s, S0, T0, R0, VOL0).delta == pytest.approx(fd, rel=1e-6)


# ---------------------------------------------------------------------------
# 10. Architecture
# ---------------------------------------------------------------------------

def test_strategies_does_not_import_flask():
    code = (
        "import sys, backend.quant.strategies; "
        "sys.exit(1 if any(m == 'flask' or m.startswith('flask.') for m in sys.modules) else 0)"
    )
    repo_root = pathlib.Path(__file__).resolve().parents[1]
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, cwd=repo_root)
    assert result.returncode == 0, "backend.quant.strategies imports Flask"


def test_plot_spot_grid_contains_strikes_spot_and_breakevens():
    from backend.quant.strategies import plot_spot_grid
    s = build_preset("iron_condor", **MARKET)
    grid = plot_spot_grid(s, S0)
    assert np.all(np.diff(grid) > 0) and grid[0] > 0
    for price in [S0, *[leg.strike for leg in s.legs], *find_breakevens(s).points]:
        assert np.any(grid == price)
    assert grid[0] < 90 and grid[-1] > 110
    with pytest.raises(ValueError, match="spot"):
        plot_spot_grid(s, 0)
