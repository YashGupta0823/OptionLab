"""Monte Carlo simulation of the underlying with geometric Brownian motion (GBM).

Model
    dS = mu S dt + sigma S dW, simulated with the exact log-space step
        S_{t+dt} = S_t exp[(mu - sigma^2 / 2) dt + sigma sqrt(dt) Z],  Z ~ N(0, 1),
    so there is no discretisation error at the simulated dates.

Drift assumption (what the probabilities mean)
    * ``drift=None`` (default) uses mu = r, the **risk-neutral** measure. This
      is the measure under which Black-Scholes prices are expectations. The
      resulting "probabilities" are pricing probabilities, not forecasts of
      real-world outcomes.
    * A user-chosen ``drift`` (an expected annual return) gives probabilities
      under that assumed **real-world** drift. They are only as good as the
      assumption.
    Either way the results are model outputs under GBM (constant volatility,
    no jumps, no fat tails), not guaranteed outcomes.

Probability of profit is a sample proportion, reported with its binomial
standard error sqrt(p (1 - p) / n_paths), which measures how much the
estimate would vary between seeds.

Risk metrics are computed on the strategy's P&L **at expiry** (undiscounted,
in position dollars, entry premiums not compounded), using
``strategies.expiry_pnl``. VaR and CVaR are expressed as P&L values (losses
are negative), as in SPEC.md §7:
    VaR_95  = 5th percentile of the P&L distribution
    CVaR_95 = mean P&L of the outcomes at or below VaR_95 (expected shortfall)
"""

from __future__ import annotations

import math
import numbers
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from backend.quant.strategies import Strategy, expiry_pnl

RISK_NEUTRAL = "risk_neutral"
USER_DRIFT = "user_drift"


@dataclass(frozen=True)
class PathSimulation:
    """Simulated price paths. ``paths[:, 0]`` is the starting spot."""

    time_grid: NDArray[np.float64]  # years, shape (n_steps + 1,)
    paths: NDArray[np.float64]      # shape (n_paths, n_steps + 1)
    drift: float                    # annual mu actually used
    drift_assumption: str           # RISK_NEUTRAL or USER_DRIFT

    @property
    def terminal_prices(self) -> NDArray[np.float64]:
        return self.paths[:, -1]


@dataclass(frozen=True)
class RiskMetrics:
    """Summary statistics of a simulated P&L distribution (position dollars)."""

    prob_profit: float          # fraction of outcomes with P&L > 0
    prob_profit_std_error: float  # binomial standard error sqrt(p(1 - p) / n)
    expected_pnl: float         # sample mean
    expected_pnl_std_error: float
    std_pnl: float
    var: float                  # P&L at the (1 - confidence) quantile
    cvar: float                 # mean P&L at or below var
    confidence: float


def _positive_int(value, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, numbers.Integral) or value < 1:
        raise ValueError(f"{name} must be a whole number >= 1, got {value!r}")
    return int(value)


def _finite(value, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, numbers.Real) or not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number, got {value!r}")
    return float(value)


def simulate_gbm_paths(
    S: float,
    T: float,
    r: float,
    sigma: float,
    n_paths: int,
    n_steps: int,
    seed: int | None = None,
    drift: float | None = None,
) -> PathSimulation:
    """Simulate ``n_paths`` GBM paths over ``T`` years in ``n_steps`` equal steps.

    ``drift=None`` means risk-neutral (mu = r). The same ``seed`` always gives
    the same paths.
    """
    S, T, r, sigma = (_finite(v, n) for v, n in ((S, "S"), (T, "T"), (r, "r"), (sigma, "sigma")))
    if S <= 0:
        raise ValueError("S must be greater than 0")
    if T <= 0:
        raise ValueError("T must be greater than 0 for a simulation")
    if sigma < 0:
        raise ValueError("sigma must be 0 or greater")
    n_paths = _positive_int(n_paths, "n_paths")
    n_steps = _positive_int(n_steps, "n_steps")
    if seed is not None and (isinstance(seed, bool) or not isinstance(seed, numbers.Integral) or seed < 0):
        raise ValueError(f"seed must be a non-negative whole number or None, got {seed!r}")

    if drift is None:
        mu, assumption = r, RISK_NEUTRAL
    else:
        mu, assumption = _finite(drift, "drift"), USER_DRIFT

    dt = T / n_steps
    rng = np.random.default_rng(seed)
    shocks = rng.standard_normal((n_paths, n_steps))
    log_steps = (mu - 0.5 * sigma**2) * dt + sigma * math.sqrt(dt) * shocks
    log_paths = np.concatenate([np.zeros((n_paths, 1)), np.cumsum(log_steps, axis=1)], axis=1)
    return PathSimulation(
        time_grid=np.linspace(0.0, T, n_steps + 1),
        paths=S * np.exp(log_paths),
        drift=mu,
        drift_assumption=assumption,
    )


def path_percentiles(paths: NDArray[np.float64], percentiles=(5, 25, 50, 75, 95)) -> dict[int, NDArray]:
    """Cross-sectional percentiles of the paths at each time step."""
    values = np.percentile(paths, percentiles, axis=0)
    return {int(p): row for p, row in zip(percentiles, values)}


def risk_metrics(pnl: NDArray[np.float64], confidence: float = 0.95) -> RiskMetrics:
    """Probability of profit, mean, VaR and CVaR of a sample of P&L outcomes."""
    pnl = np.asarray(pnl, dtype=float).ravel()
    if pnl.size == 0 or not np.all(np.isfinite(pnl)):
        raise ValueError("pnl must be a non-empty array of finite values")
    if not 0 < confidence < 1:
        raise ValueError("confidence must be between 0 and 1")
    var = float(np.quantile(pnl, 1 - confidence))
    tail = pnl[pnl <= var]
    std = float(pnl.std(ddof=1)) if pnl.size > 1 else 0.0
    # Probability of profit is a sample proportion of n independent paths, so
    # its standard error is the binomial sqrt(p (1 - p) / n).
    prob_profit = float(np.mean(pnl > 0))
    return RiskMetrics(
        prob_profit=prob_profit,
        prob_profit_std_error=math.sqrt(prob_profit * (1 - prob_profit) / pnl.size),
        expected_pnl=float(pnl.mean()),
        expected_pnl_std_error=std / math.sqrt(pnl.size),
        std_pnl=std,
        var=var,
        # By definition CVaR <= VaR. When many outcomes equal VaR exactly (capped
        # losses, e.g. a spread at max loss), summation rounding can put the mean
        # one ulp above VaR, so clamp it.
        cvar=min(float(tail.mean()), var),
        confidence=confidence,
    )


def strategy_pnl_distribution(strategy: Strategy, terminal_prices: NDArray[np.float64]) -> NDArray:
    """Expiry P&L of the strategy for every simulated terminal price."""
    return np.asarray(expiry_pnl(strategy, terminal_prices))


def histogram(values: NDArray[np.float64], bins: int = 60) -> dict[str, list[float]]:
    """Bin edges and counts, ready for a bar chart."""
    counts, edges = np.histogram(values, bins=_positive_int(bins, "bins"))
    return {"edges": edges.tolist(), "counts": counts.tolist()}
