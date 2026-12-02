"""Tests for backend.quant.black_scholes.

Written before the implementation (test-driven). Expected values come from
theory (identities, limits) or from published textbook examples (Hull,
*Options, Futures, and Other Derivatives*), never from the implementation.

Units under test (SPEC.md §4.2):
    theta -> per calendar day (annual theta / 365)
    vega  -> per 1 percentage point of sigma (raw / 100)
    rho   -> per 1 percentage point of r (raw / 100)
"""

import math
import pathlib
import subprocess
import sys

import numpy as np
import pytest

from backend.quant.black_scholes import (
    Greeks,
    bs_greeks,
    bs_price,
    call_price,
    d1_d2,
    put_price,
)

GREEK_NAMES = ("delta", "gamma", "theta", "vega", "rho")


# ---------------------------------------------------------------------------
# 1. Known textbook values
# ---------------------------------------------------------------------------

class TestTextbookValues:
    def test_hull_example_call_and_put(self):
        # Hull, Example 15.6: S=42, K=40, r=10%, sigma=20%, T=0.5 -> c=4.76, p=0.81
        assert call_price(42, 40, 0.5, 0.10, 0.20) == pytest.approx(4.76, abs=0.005)
        assert put_price(42, 40, 0.5, 0.10, 0.20) == pytest.approx(0.81, abs=0.005)

    def test_hull_example_d1_d2(self):
        # Hull, Example 15.6 reports d1 = 0.7693, d2 = 0.6278
        d1, d2 = d1_d2(42, 40, 0.5, 0.10, 0.20)
        assert d1 == pytest.approx(0.7693, abs=1e-4)
        assert d2 == pytest.approx(0.6278, abs=1e-4)

    def test_spec_at_the_money_example(self):
        # SPEC.md §6.2 example, S=K=100, T=0.25, r=5%, sigma=20%
        assert call_price(100, 100, 0.25, 0.05, 0.20) == pytest.approx(4.6150, abs=1e-4)

    def test_hull_greeks_example(self):
        # Hull, Ch. 19 running example: S=49, K=50, r=5%, sigma=20%, T=20 weeks.
        # Published values: call 2.40, delta 0.522, gamma 0.066,
        # theta -4.31/yr (-0.0118 per calendar day), vega 12.1 (0.121 per 1%),
        # rho 8.91 (0.0891 per 1%).
        S, K, T, r, sigma = 49, 50, 20 / 52, 0.05, 0.20
        assert call_price(S, K, T, r, sigma) == pytest.approx(2.40, abs=0.005)
        g = bs_greeks(S, K, T, r, sigma, "call")
        assert g.delta == pytest.approx(0.522, abs=0.0005)
        assert g.gamma == pytest.approx(0.066, abs=0.0005)
        assert g.theta == pytest.approx(-4.31 / 365, abs=0.00005)
        assert g.vega == pytest.approx(0.121, abs=0.0005)
        assert g.rho == pytest.approx(0.0891, abs=0.00005)

    def test_bs_price_dispatches_on_option_type(self):
        args = (42, 40, 0.5, 0.10, 0.20)
        assert bs_price(*args, option_type="call") == call_price(*args)
        assert bs_price(*args, option_type="put") == put_price(*args)


# ---------------------------------------------------------------------------
# 2. Put-call parity and Greek parity relations
# ---------------------------------------------------------------------------

def _random_inputs(n=500, seed=12345):
    rng = np.random.default_rng(seed)
    S = rng.uniform(1, 500, n)
    K = S * rng.uniform(0.5, 1.5, n)
    T = rng.uniform(0.001, 5, n)
    r = rng.uniform(-0.1, 0.5, n)
    sigma = rng.uniform(0.001, 2, n)
    return S, K, T, r, sigma


class TestParity:
    def test_put_call_parity_on_random_grid(self):
        S, K, T, r, sigma = _random_inputs()
        lhs = call_price(S, K, T, r, sigma) - put_price(S, K, T, r, sigma)
        rhs = S - K * np.exp(-r * T)
        np.testing.assert_allclose(lhs, rhs, rtol=0, atol=1e-10)

    def test_put_call_parity_at_expiry(self):
        S = np.array([80.0, 100.0, 120.0])
        lhs = call_price(S, 100, 0, 0.05, 0.2) - put_price(S, 100, 0, 0.05, 0.2)
        np.testing.assert_allclose(lhs, S - 100, atol=1e-12)

    def test_greek_parity_relations(self):
        # Differentiating C - P = S - K e^{-rT}:
        #   delta_c - delta_p = 1, gamma and vega equal,
        #   theta_c - theta_p = -r K e^{-rT} / 365,  rho_c - rho_p = K T e^{-rT} / 100
        S, K, T, r, sigma = _random_inputs(seed=7)
        c = bs_greeks(S, K, T, r, sigma, "call")
        p = bs_greeks(S, K, T, r, sigma, "put")
        disc_K = K * np.exp(-r * T)
        np.testing.assert_allclose(c.delta - p.delta, 1.0, atol=1e-12)
        np.testing.assert_allclose(c.gamma, p.gamma, rtol=1e-12, atol=1e-15)
        np.testing.assert_allclose(c.vega, p.vega, rtol=1e-12, atol=1e-15)
        np.testing.assert_allclose(c.theta - p.theta, -r * disc_K / 365, atol=1e-10)
        np.testing.assert_allclose(c.rho - p.rho, disc_K * T / 100, atol=1e-10)


# ---------------------------------------------------------------------------
# 3. Analytical Greeks vs finite differences
# ---------------------------------------------------------------------------

# (S, K, T, r, sigma): ATM, ITM, OTM, short-dated, long-dated, high vol, negative rate
FD_CASES = [
    (100, 100, 0.25, 0.05, 0.20),
    (120, 100, 0.50, 0.03, 0.25),
    (80, 100, 1.00, 0.05, 0.30),
    (100, 105, 0.02, 0.01, 0.15),
    (50, 45, 3.00, 0.08, 0.40),
    (100, 100, 0.75, 0.02, 1.20),
    (100, 95, 0.50, -0.01, 0.20),
]


def _finite_difference_greeks(S, K, T, r, sigma, option_type):
    """Central finite differences of the price, converted to the reporting units."""
    def price(S_=S, T_=T, r_=r, sigma_=sigma):
        return bs_price(S_, K, T_, r_, sigma_, option_type)

    h_S = 1e-3 * S
    h = 1e-5
    return {
        "delta": (price(S_=S + h_S) - price(S_=S - h_S)) / (2 * h_S),
        "gamma": (price(S_=S + h_S) - 2 * price() + price(S_=S - h_S)) / h_S**2,
        # theta is the change in value as calendar time passes, i.e. -dV/dT
        "theta": -(price(T_=T + h) - price(T_=T - h)) / (2 * h) / 365,
        "vega": (price(sigma_=sigma + h) - price(sigma_=sigma - h)) / (2 * h) / 100,
        "rho": (price(r_=r + h) - price(r_=r - h)) / (2 * h) / 100,
    }


@pytest.mark.parametrize("option_type", ["call", "put"])
@pytest.mark.parametrize("S, K, T, r, sigma", FD_CASES)
def test_greeks_match_finite_differences(S, K, T, r, sigma, option_type):
    analytic = bs_greeks(S, K, T, r, sigma, option_type)
    numeric = _finite_difference_greeks(S, K, T, r, sigma, option_type)
    for name in GREEK_NAMES:
        assert getattr(analytic, name) == pytest.approx(numeric[name], abs=1e-4), name


# ---------------------------------------------------------------------------
# 4. Zero time to expiration and other degenerate limits
# ---------------------------------------------------------------------------

@pytest.mark.filterwarnings("error")  # any RuntimeWarning (e.g. divide by zero) fails
class TestExpiry:
    @pytest.mark.parametrize(
        "S, expected_call, expected_put",
        [(120, 20, 0), (80, 0, 20), (100, 0, 0)],
    )
    def test_price_is_intrinsic_value(self, S, expected_call, expected_put):
        assert call_price(S, 100, 0, 0.05, 0.2) == expected_call
        assert put_price(S, 100, 0, 0.05, 0.2) == expected_put

    @pytest.mark.parametrize(
        "S, call_delta, put_delta",
        [(120, 1.0, 0.0), (80, 0.0, -1.0), (100, 0.5, -0.5)],
    )
    def test_greeks_at_expiry(self, S, call_delta, put_delta):
        c = bs_greeks(S, 100, 0, 0.05, 0.2, "call")
        p = bs_greeks(S, 100, 0, 0.05, 0.2, "put")
        assert c.delta == call_delta
        assert p.delta == put_delta
        for g in (c, p):
            assert g.gamma == 0.0
            assert g.theta == 0.0
            assert g.vega == 0.0
            assert g.rho == 0.0

    def test_vectorised_expiry_has_no_nan(self):
        S = np.linspace(50, 150, 101)  # includes S == K exactly
        for option_type in ("call", "put"):
            assert np.all(np.isfinite(bs_price(S, 100, 0, 0.05, 0.2, option_type)))
            for value in bs_greeks(S, 100, 0, 0.05, 0.2, option_type):
                assert np.all(np.isfinite(value))

    def test_mixed_zero_and_positive_T(self):
        T = np.array([0.0, 0.25, 0.0, 1.0])
        prices = call_price(110, 100, T, 0.05, 0.2)
        assert prices[0] == 10.0 and prices[2] == 10.0
        assert prices[1] == pytest.approx(call_price(110, 100, 0.25, 0.05, 0.2), abs=1e-14)
        assert prices[3] == pytest.approx(call_price(110, 100, 1.0, 0.05, 0.2), abs=1e-14)

    def test_price_converges_to_intrinsic_as_T_shrinks(self):
        for S in (90, 110):
            assert call_price(S, 100, 1e-10, 0.05, 0.2) == pytest.approx(max(S - 100, 0), abs=1e-6)
            assert put_price(S, 100, 1e-10, 0.05, 0.2) == pytest.approx(max(100 - S, 0), abs=1e-6)

    def test_zero_volatility_is_discounted_intrinsic(self):
        # sigma = 0: the underlying grows deterministically at r, so
        # C = max(S - K e^{-rT}, 0) and P = max(K e^{-rT} - S, 0)
        S, K, T, r = 100, 100, 1.0, 0.05
        disc_K = K * math.exp(-r * T)
        assert call_price(S, K, T, r, 0.0) == pytest.approx(S - disc_K, abs=1e-12)
        assert put_price(S, K, T, r, 0.0) == 0.0
        g = bs_greeks(S, K, T, r, 0.0, "call")
        assert g.delta == 1.0
        assert g.gamma == 0.0
        assert g.vega == 0.0
        assert g.theta == pytest.approx(-r * disc_K / 365, abs=1e-12)
        assert g.rho == pytest.approx(disc_K * T / 100, abs=1e-12)

    @pytest.mark.parametrize("S", [90, 110])
    @pytest.mark.parametrize("option_type", ["call", "put"])
    def test_zero_volatility_is_continuous_limit(self, S, option_type):
        # Results at sigma = 0 must match the Black-Scholes formula at tiny sigma
        exact = bs_greeks(S, 100, 0.5, 0.05, 0.0, option_type)
        near = bs_greeks(S, 100, 0.5, 0.05, 1e-6, option_type)
        assert bs_price(S, 100, 0.5, 0.05, 0.0, option_type) == pytest.approx(
            bs_price(S, 100, 0.5, 0.05, 1e-6, option_type), abs=1e-10
        )
        for name in GREEK_NAMES:
            assert getattr(exact, name) == pytest.approx(getattr(near, name), abs=1e-8), name

    def test_extreme_inputs_stay_finite(self):
        # Very deep ITM/OTM, very high vol and long expiry must not overflow or go negative
        S = np.array([1e-6, 1e6, 100.0, 100.0])
        sigma = np.array([0.2, 0.2, 5.0, 1e-9])
        for option_type in ("call", "put"):
            prices = bs_price(S, 100, 5.0, 0.05, sigma, option_type)
            assert np.all(np.isfinite(prices)) and np.all(prices >= 0)
            for value in bs_greeks(S, 100, 5.0, 0.05, sigma, option_type):
                assert np.all(np.isfinite(value))


# ---------------------------------------------------------------------------
# 5. Invalid inputs
# ---------------------------------------------------------------------------

VALID = {"S": 100, "K": 100, "T": 0.5, "r": 0.05, "sigma": 0.2}


@pytest.mark.parametrize(
    "field, bad_value",
    [
        ("S", 0), ("S", -1), ("K", 0), ("K", -50), ("T", -0.01), ("sigma", -0.2),
        ("S", float("nan")), ("K", float("inf")), ("T", float("nan")),
        ("r", float("inf")), ("r", float("nan")), ("sigma", float("inf")),
        ("S", None), ("K", "abc"),
        ("S", np.array([100.0, -1.0, 90.0])),  # one bad element in an array
    ],
)
@pytest.mark.parametrize("func", ["price", "greeks"])
def test_invalid_inputs_raise_value_error_naming_the_field(field, bad_value, func):
    kwargs = {**VALID, field: bad_value}
    with pytest.raises(ValueError, match=rf"\b{field}\b"):
        if func == "price":
            bs_price(**kwargs, option_type="call")
        else:
            bs_greeks(**kwargs, option_type="call")


@pytest.mark.parametrize("option_type", ["CALL", "c", "straddle", "", None])
def test_invalid_option_type(option_type):
    with pytest.raises(ValueError, match="option_type"):
        bs_price(**VALID, option_type=option_type)
    with pytest.raises(ValueError, match="option_type"):
        bs_greeks(**VALID, option_type=option_type)


@pytest.mark.parametrize("T, sigma", [(0.0, 0.2), (0.5, 0.0)])
def test_d1_d2_undefined_without_volatility(T, sigma):
    with pytest.raises(ValueError, match="undefined"):
        d1_d2(100, 100, T, 0.05, sigma)


def test_incompatible_array_shapes():
    with pytest.raises(ValueError, match="broadcast"):
        call_price(np.ones(3) * 100, np.ones(4) * 100, 0.5, 0.05, 0.2)


# ---------------------------------------------------------------------------
# 6. Scalar vs vectorised consistency
# ---------------------------------------------------------------------------

class TestVectorisation:
    def test_scalar_inputs_return_python_floats(self):
        assert type(call_price(100, 100, 0.5, 0.05, 0.2)) is float
        g = bs_greeks(100, 100, 0.5, 0.05, 0.2, "put")
        assert isinstance(g, Greeks)
        assert all(type(v) is float for v in g)

    def test_numpy_scalar_inputs_return_python_floats(self):
        assert type(call_price(np.float64(100), 100, 0.5, 0.05, 0.2)) is float

    def test_array_inputs_return_arrays_with_broadcast_shape(self):
        S = np.linspace(50, 150, 11)
        assert call_price(S, 100, 0.5, 0.05, 0.2).shape == (11,)
        # S as a column, sigma as a row -> a (11, 3) scenario grid
        grid = put_price(S[:, None], 100, 0.5, 0.05, np.array([0.1, 0.2, 0.3]))
        assert grid.shape == (11, 3)
        for value in bs_greeks(S[:, None], 100, 0.5, 0.05, np.array([0.1, 0.2, 0.3]), "call"):
            assert value.shape == (11, 3)

    def test_python_lists_are_accepted(self):
        assert call_price([90, 100, 110], 100, 0.5, 0.05, 0.2).shape == (3,)

    @pytest.mark.parametrize("option_type", ["call", "put"])
    def test_vectorised_equals_scalar_loop(self, option_type):
        S, K, T, r, sigma = _random_inputs(n=200, seed=99)
        T[::10] = 0.0       # include expired options
        sigma[5::20] = 0.0  # include zero volatility
        vec_price = bs_price(S, K, T, r, sigma, option_type)
        vec_greeks = bs_greeks(S, K, T, r, sigma, option_type)
        for i in range(len(S)):
            args = (S[i], K[i], T[i], r[i], sigma[i], option_type)
            assert bs_price(*args) == pytest.approx(vec_price[i], rel=1e-14, abs=1e-14)
            scalar_greeks = bs_greeks(*args)
            for name in GREEK_NAMES:
                assert getattr(scalar_greeks, name) == pytest.approx(
                    getattr(vec_greeks, name)[i], rel=1e-14, abs=1e-14
                ), name

    def test_inputs_are_not_modified(self):
        S = np.array([90.0, 100.0, 110.0])
        original = S.copy()
        call_price(S, 100, 0.5, 0.05, 0.2)
        bs_greeks(S, 100, 0.5, 0.05, 0.2, "call")
        np.testing.assert_array_equal(S, original)


# ---------------------------------------------------------------------------
# 7. No-arbitrage bounds and monotonicity
# ---------------------------------------------------------------------------

def test_no_arbitrage_bounds():
    S, K, T, r, sigma = _random_inputs(seed=3)
    disc_K = K * np.exp(-r * T)
    c = call_price(S, K, T, r, sigma)
    p = put_price(S, K, T, r, sigma)
    tol = 1e-10
    assert np.all(c >= np.maximum(S - disc_K, 0) - tol) and np.all(c <= S + tol)
    assert np.all(p >= np.maximum(disc_K - S, 0) - tol) and np.all(p <= disc_K + tol)


def test_call_price_increases_with_spot_and_volatility():
    S = np.linspace(50, 150, 201)
    assert np.all(np.diff(call_price(S, 100, 0.5, 0.05, 0.2)) > 0)
    sigma = np.linspace(0.05, 1.0, 100)
    assert np.all(np.diff(call_price(100, 100, 0.5, 0.05, sigma)) > 0)


# ---------------------------------------------------------------------------
# 8. Architecture: the quant package must not depend on Flask
# ---------------------------------------------------------------------------

def test_black_scholes_does_not_import_flask():
    code = (
        "import sys, backend.quant.black_scholes; "
        "sys.exit(1 if any(m == 'flask' or m.startswith('flask.') for m in sys.modules) else 0)"
    )
    repo_root = pathlib.Path(__file__).resolve().parents[1]
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, cwd=repo_root)
    assert result.returncode == 0, "backend.quant.black_scholes imports Flask"
