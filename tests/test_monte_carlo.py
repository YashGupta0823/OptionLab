"""Tests for backend.quant.monte_carlo.

Statistical checks use fixed seeds (deterministic) and 3-standard-error bands
derived from theory, as in SPEC.md §7.
"""

import math

import numpy as np
import pytest
from scipy.stats import norm

from backend.quant.black_scholes import call_price
from backend.quant.monte_carlo import (
    RISK_NEUTRAL,
    USER_DRIFT,
    histogram,
    path_percentiles,
    risk_metrics,
    simulate_gbm_paths,
    strategy_pnl_distribution,
)
from backend.quant.strategies import build_preset, long_call

S0, T0, R0, VOL0 = 100.0, 0.5, 0.05, 0.25


def test_paths_shape_start_and_positivity():
    sim = simulate_gbm_paths(S0, T0, R0, VOL0, n_paths=500, n_steps=20, seed=1)
    assert sim.paths.shape == (500, 21)
    assert sim.time_grid[0] == 0 and sim.time_grid[-1] == pytest.approx(T0)
    assert np.all(sim.paths[:, 0] == S0)
    assert np.all(sim.paths > 0)
    assert sim.drift_assumption == RISK_NEUTRAL and sim.drift == R0


def test_seed_reproducibility():
    a = simulate_gbm_paths(S0, T0, R0, VOL0, 200, 10, seed=7).paths
    b = simulate_gbm_paths(S0, T0, R0, VOL0, 200, 10, seed=7).paths
    c = simulate_gbm_paths(S0, T0, R0, VOL0, 200, 10, seed=8).paths
    np.testing.assert_array_equal(a, b)
    assert not np.array_equal(a, c)


@pytest.mark.parametrize("drift", [None, 0.15])
def test_terminal_mean_matches_drift_within_3_standard_errors(drift):
    sim = simulate_gbm_paths(S0, T0, R0, VOL0, n_paths=20000, n_steps=1, seed=11, drift=drift)
    mu = R0 if drift is None else drift
    expected = S0 * math.exp(mu * T0)
    st = sim.terminal_prices
    assert abs(st.mean() - expected) < 3 * st.std(ddof=1) / math.sqrt(st.size)
    assert sim.drift_assumption == (RISK_NEUTRAL if drift is None else USER_DRIFT)


def test_discounted_call_payoff_matches_black_scholes():
    sim = simulate_gbm_paths(S0, T0, R0, VOL0, n_paths=20000, n_steps=5, seed=3)
    payoff = math.exp(-R0 * T0) * np.maximum(sim.terminal_prices - 100, 0)
    se = payoff.std(ddof=1) / math.sqrt(payoff.size)
    assert abs(payoff.mean() - call_price(S0, 100, T0, R0, VOL0)) < 3 * se


def test_long_call_probability_of_profit_matches_analytic():
    # Risk-neutral P(S_T > K + premium) = N(d2) evaluated at strike K + premium
    strategy = long_call(S0, T0, R0, VOL0, strike=100, multiplier=1)
    breakeven = 100 + strategy.legs[0].premium
    d2 = (math.log(S0 / breakeven) + (R0 - 0.5 * VOL0**2) * T0) / (VOL0 * math.sqrt(T0))
    sim = simulate_gbm_paths(S0, T0, R0, VOL0, n_paths=20000, n_steps=1, seed=5)
    metrics = risk_metrics(strategy_pnl_distribution(strategy, sim.terminal_prices))
    p = norm.cdf(d2)
    assert abs(metrics.prob_profit - p) < 3 * math.sqrt(p * (1 - p) / 20000)


def test_risk_metric_definitions_on_known_sample():
    pnl = np.arange(100.0) - 50  # -50 ... 49
    m = risk_metrics(pnl, confidence=0.95)
    assert m.prob_profit == pytest.approx(49 / 100)
    assert m.expected_pnl == pytest.approx(-0.5)
    assert m.var == pytest.approx(np.quantile(pnl, 0.05))     # -45.05
    assert m.cvar == pytest.approx(np.mean([-50, -49, -48, -47, -46]))


def test_risk_metric_ordering_for_presets():
    sim = simulate_gbm_paths(S0, T0, R0, VOL0, 5000, 10, seed=21)
    for name in ("bull_call_spread", "long_straddle", "iron_condor"):
        m = risk_metrics(strategy_pnl_distribution(build_preset(name, S0, T0, R0, VOL0),
                                                   sim.terminal_prices))
        assert m.cvar <= m.var <= m.expected_pnl
        assert 0 <= m.prob_profit <= 1


def test_iron_condor_losses_are_capped_by_max_loss():
    strategy = build_preset("iron_condor", S0, T0, R0, VOL0)
    sim = simulate_gbm_paths(S0, T0, R0, 0.6, 5000, 5, seed=2)
    pnl = strategy_pnl_distribution(strategy, sim.terminal_prices)
    # Exact max loss = -(wing width 5 - credit) x 100; no simulated outcome may be worse
    credit = strategy.legs[1].premium - strategy.legs[0].premium \
        + strategy.legs[2].premium - strategy.legs[3].premium
    assert pnl.min() >= -(5 - credit) * 100 - 1e-9
    assert pnl.min() == pytest.approx(-(5 - credit) * 100)  # high vol: the cap is reached


def test_path_percentiles_and_histogram():
    sim = simulate_gbm_paths(S0, T0, R0, VOL0, 1000, 12, seed=4)
    bands = path_percentiles(sim.paths)
    assert set(bands) == {5, 25, 50, 75, 95}
    assert np.all(bands[5] <= bands[50]) and np.all(bands[50] <= bands[95])
    h = histogram(sim.terminal_prices, bins=30)
    assert len(h["edges"]) == 31 and sum(h["counts"]) == 1000


@pytest.mark.parametrize(
    "kwargs, field",
    [
        (dict(S=0), "S"), (dict(T=0), "T"), (dict(sigma=-0.1), "sigma"),
        (dict(n_paths=0), "n_paths"), (dict(n_steps=2.5), "n_steps"),
        (dict(seed=-1), "seed"), (dict(drift=float("nan")), "drift"),
    ],
)
def test_invalid_simulation_inputs(kwargs, field):
    args = dict(S=S0, T=T0, r=R0, sigma=VOL0, n_paths=10, n_steps=5, seed=None, drift=None)
    args.update(kwargs)
    with pytest.raises(ValueError, match=field):
        simulate_gbm_paths(**args)
