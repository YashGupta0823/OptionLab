"""Black-Scholes prices and Greeks for European options (no dividends).

Model (SPEC.md §4.1): the underlying follows geometric Brownian motion with
constant volatility ``sigma`` and continuously compounded risk-free rate ``r``.

    d1 = [ln(S/K) + (r + sigma^2 / 2) T] / (sigma sqrt(T))
    d2 = d1 - sigma sqrt(T)
    C  = S N(d1) - K e^{-rT} N(d2)
    P  = K e^{-rT} N(-d2) - S N(-d1)

N is the standard normal CDF and n its PDF.

Inputs
    S      spot price            (> 0)
    K      strike price          (> 0)
    T      time to expiry, years (>= 0)
    r      risk-free rate        (any finite value; 0.05 means 5%)
    sigma  volatility            (>= 0; 0.20 means 20%)

Every input may be a scalar, a list or a NumPy array. Arrays are broadcast
together, so one call can price a whole grid of spots or volatilities. If all
inputs are scalars, the results are plain Python floats.

Reporting units for the Greeks (SPEC.md §4.2)
    delta  per $1 change in S
    gamma  per $1 change in S, per $1 change in S
    theta  per calendar day (annual theta / 365); negative means value lost per day
    vega   per 1 percentage point change in sigma (raw vega / 100)
    rho    per 1 percentage point change in r (raw rho / 100)

Degenerate cases: where Greeks are undefined
    When the total volatility sigma*sqrt(T) is zero (T = 0 or sigma = 0) the
    formula divides by zero. Below ``MIN_TOTAL_VOL`` we use the exact limit of
    the formula instead. The underlying is then deterministic: it grows to
    S e^{rT}, so the option is worth its discounted intrinsic value
        C = max(S - K e^{-rT}, 0),   P = max(K e^{-rT} - S, 0).
    At T = 0 this is the ordinary payoff max(S - K, 0) / max(K - S, 0).

    In this regime the Greeks are reported as follows:
    * delta: 1 (call) or -1 (put) in the money, 0 out of the money. Exactly
      at the money (S = K e^{-rT}) the true delta jumps and is undefined; we
      report +0.5 / -0.5, which is the limit of N(d1) as sigma*sqrt(T) -> 0.
    * gamma: 0. At the money the true gamma is an infinite spike (undefined);
      we report 0 rather than inf so results stay finite and JSON-safe.
    * vega: 0 (an option with no remaining uncertainty has no volatility exposure).
    * theta: for T > 0 with sigma = 0 it is the carry of the discounted strike,
      -r K e^{-rT} (call, in the money) or +r K e^{-rT} (put, in the money),
      halved at the money. For an expired option (T = 0) theta is reported
      as 0, because there is no time left to decay.
    * rho: K T e^{-rT} (call) or -K T e^{-rT} (put) in the money, halved at
      the money, which is 0 at T = 0.
    None of these cases return NaN or inf, and none raise warnings.

Invalid inputs (S <= 0, K <= 0, T < 0, sigma < 0, NaN, inf, non-numeric
values, or shapes that cannot be broadcast) raise ``ValueError`` with a
message that names the offending parameter. A single bad element in an array
rejects the whole call: we never silently return NaN for part of a grid.
"""

from __future__ import annotations

from typing import NamedTuple, Union

import numpy as np
from numpy.typing import ArrayLike, NDArray
from scipy.stats import norm

FloatOrArray = Union[float, NDArray[np.float64]]

#: Below this total volatility sigma*sqrt(T) the zero-volatility limit is used.
MIN_TOTAL_VOL = 1e-12

DAYS_PER_YEAR = 365.0
PERCENT = 100.0

_OPTION_TYPES = ("call", "put")


class Greeks(NamedTuple):
    """Option Greeks in reporting units (see module docstring)."""

    delta: FloatOrArray
    gamma: FloatOrArray
    theta: FloatOrArray
    vega: FloatOrArray
    rho: FloatOrArray


# ---------------------------------------------------------------------------
# Input handling
# ---------------------------------------------------------------------------

def _as_float_array(value: ArrayLike, name: str) -> NDArray[np.float64]:
    """Convert to a float array, rejecting non-numeric and non-finite values."""
    try:
        array = np.asarray(value, dtype=float)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be numeric, got {value!r}") from None
    if not np.all(np.isfinite(array)):
        raise ValueError(f"{name} must be finite (no NaN or infinity)")
    return array


def _prepare_inputs(S, K, T, r, sigma):
    """Validate the five model inputs and broadcast them to one common shape.

    Returns ``(S, K, T, r, sigma, is_scalar)``.
    """
    S = _as_float_array(S, "S")
    K = _as_float_array(K, "K")
    T = _as_float_array(T, "T")
    r = _as_float_array(r, "r")
    sigma = _as_float_array(sigma, "sigma")

    if np.any(S <= 0):
        raise ValueError("S (spot price) must be greater than 0")
    if np.any(K <= 0):
        raise ValueError("K (strike price) must be greater than 0")
    if np.any(T < 0):
        raise ValueError("T (time to expiry) must be 0 or greater")
    if np.any(sigma < 0):
        raise ValueError("sigma (volatility) must be 0 or greater")

    is_scalar = all(a.ndim == 0 for a in (S, K, T, r, sigma))
    try:
        S, K, T, r, sigma = np.broadcast_arrays(S, K, T, r, sigma)
    except ValueError:
        raise ValueError(
            "S, K, T, r and sigma have shapes that cannot be broadcast together"
        ) from None
    return S, K, T, r, sigma, is_scalar


def _check_option_type(option_type: str) -> None:
    if option_type not in _OPTION_TYPES:
        raise ValueError(f"option_type must be 'call' or 'put', got {option_type!r}")


def _output(value: NDArray[np.float64], is_scalar: bool) -> FloatOrArray:
    return float(value) if is_scalar else value


# ---------------------------------------------------------------------------
# Core formulas
# ---------------------------------------------------------------------------

def _d1_d2_core(S, K, T, r, sigma):
    """d1, d2 and a mask of where the regular formula applies.

    Where sigma*sqrt(T) < MIN_TOTAL_VOL, d1 and d2 are set to 0 and must not
    be used. A safe denominator avoids division-by-zero warnings.
    """
    total_vol = sigma * np.sqrt(T)
    regular = total_vol >= MIN_TOTAL_VOL
    safe_vol = np.where(regular, total_vol, 1.0)
    d1 = np.where(regular, (np.log(S / K) + (r + 0.5 * sigma**2) * T) / safe_vol, 0.0)
    d2 = np.where(regular, d1 - total_vol, 0.0)
    return d1, d2, regular


def _call_moneyness_weight(S, disc_K):
    """1 if S > K e^{-rT}, 0 if below, 0.5 exactly at the money (zero-vol limit of N(d2))."""
    return 0.5 * (1.0 + np.sign(S - disc_K))


def d1_d2(S: ArrayLike, K: ArrayLike, T: ArrayLike, r: ArrayLike, sigma: ArrayLike):
    """Return ``(d1, d2)``.

    d1 = [ln(S/K) + (r + sigma^2/2) T] / (sigma sqrt(T)),  d2 = d1 - sigma sqrt(T).
    Raises ``ValueError`` when sigma*sqrt(T) is zero, because d1 is then undefined.
    """
    S, K, T, r, sigma, is_scalar = _prepare_inputs(S, K, T, r, sigma)
    d1, d2, regular = _d1_d2_core(S, K, T, r, sigma)
    if not np.all(regular):
        raise ValueError("d1 and d2 are undefined when sigma * sqrt(T) is 0")
    return _output(d1, is_scalar), _output(d2, is_scalar)


def bs_price(
    S: ArrayLike,
    K: ArrayLike,
    T: ArrayLike,
    r: ArrayLike,
    sigma: ArrayLike,
    option_type: str = "call",
) -> FloatOrArray:
    """Black-Scholes price of a European call or put.

    Call: S N(d1) - K e^{-rT} N(d2).   Put: K e^{-rT} N(-d2) - S N(-d1).
    When sigma*sqrt(T) is 0 the discounted intrinsic value is returned instead.
    """
    _check_option_type(option_type)
    S, K, T, r, sigma, is_scalar = _prepare_inputs(S, K, T, r, sigma)
    d1, d2, regular = _d1_d2_core(S, K, T, r, sigma)
    disc_K = K * np.exp(-r * T)

    if option_type == "call":
        formula = S * norm.cdf(d1) - disc_K * norm.cdf(d2)
        limit = np.maximum(S - disc_K, 0.0)
    else:
        formula = disc_K * norm.cdf(-d2) - S * norm.cdf(-d1)
        limit = np.maximum(disc_K - S, 0.0)

    # Clip tiny negative values caused by floating-point cancellation deep out of the money.
    price = np.where(regular, np.maximum(formula, 0.0), limit)
    return _output(price, is_scalar)


def call_price(S: ArrayLike, K: ArrayLike, T: ArrayLike, r: ArrayLike, sigma: ArrayLike) -> FloatOrArray:
    """Black-Scholes European call price. Same as ``bs_price(..., "call")``."""
    return bs_price(S, K, T, r, sigma, "call")


def put_price(S: ArrayLike, K: ArrayLike, T: ArrayLike, r: ArrayLike, sigma: ArrayLike) -> FloatOrArray:
    """Black-Scholes European put price. Same as ``bs_price(..., "put")``."""
    return bs_price(S, K, T, r, sigma, "put")


def bs_greeks(
    S: ArrayLike,
    K: ArrayLike,
    T: ArrayLike,
    r: ArrayLike,
    sigma: ArrayLike,
    option_type: str = "call",
) -> Greeks:
    """Delta, gamma, theta (per day), vega (per 1%) and rho (per 1%).

    Formulas (annual, raw units, before scaling):
        delta  call N(d1)                                put N(d1) - 1
        gamma  n(d1) / (S sigma sqrt(T))                 (same for both)
        vega   S n(d1) sqrt(T)                           (same for both)
        theta  call -S n(d1) sigma / (2 sqrt(T)) - r K e^{-rT} N(d2)
               put  -S n(d1) sigma / (2 sqrt(T)) + r K e^{-rT} N(-d2)
        rho    call K T e^{-rT} N(d2)                    put -K T e^{-rT} N(-d2)

    The module docstring explains the values used when sigma*sqrt(T) is 0.
    """
    _check_option_type(option_type)
    S, K, T, r, sigma, is_scalar = _prepare_inputs(S, K, T, r, sigma)
    d1, d2, regular = _d1_d2_core(S, K, T, r, sigma)
    disc_K = K * np.exp(-r * T)
    sqrt_T = np.sqrt(T)
    pdf_d1 = norm.pdf(d1)
    safe_S_vol = np.where(regular, S * sigma * sqrt_T, 1.0)
    safe_sqrt_T = np.where(regular, sqrt_T, 1.0)

    # Regular Black-Scholes Greeks, in raw annual units.
    gamma = pdf_d1 / safe_S_vol
    vega = S * pdf_d1 * sqrt_T
    decay = -S * pdf_d1 * sigma / (2.0 * safe_sqrt_T)

    # Zero-volatility limit: probability-like weights become 0, 0.5 or 1.
    call_weight = _call_moneyness_weight(S, disc_K)
    put_weight = 1.0 - call_weight
    expired = T == 0

    if option_type == "call":
        delta = np.where(regular, norm.cdf(d1), call_weight)
        theta = np.where(regular, decay - r * disc_K * norm.cdf(d2), -r * disc_K * call_weight)
        rho = np.where(regular, disc_K * T * norm.cdf(d2), disc_K * T * call_weight)
    else:
        delta = np.where(regular, -norm.cdf(-d1), -put_weight)
        theta = np.where(regular, decay + r * disc_K * norm.cdf(-d2), r * disc_K * put_weight)
        rho = np.where(regular, -disc_K * T * norm.cdf(-d2), -disc_K * T * put_weight)

    gamma = np.where(regular, gamma, 0.0)
    vega = np.where(regular, vega, 0.0)
    theta = np.where(expired, 0.0, theta)

    return Greeks(
        delta=_output(delta, is_scalar),
        gamma=_output(gamma, is_scalar),
        theta=_output(theta / DAYS_PER_YEAR, is_scalar),
        vega=_output(vega / PERCENT, is_scalar),
        rho=_output(rho / PERCENT, is_scalar),
    )
