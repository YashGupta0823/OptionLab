"""Multi-leg European option strategies: P&L, breakevens, extremes, Greeks, presets.

Vocabulary and units
    * An ``OptionLeg`` is one line of a position: call/put, long/short, strike,
      entry premium and quantity. Strike and premium are **per share**;
      quantity is a number of **contracts**.
    * A ``Strategy`` is a tuple of legs that share one expiry, plus an explicit
      contract ``multiplier`` (shares per contract, 100 for US equity options;
      use 1 for per-share figures).
    * Every position total (P&L, net premium, position value, max profit/loss,
      Greeks) is in **dollars for the whole position**:
          per-share amount x sign x quantity x multiplier,  sign = +1 long, -1 short.
      Strikes, premiums and breakevens stay per share and never scale.

Value versus P&L
    * Theoretical value: what the model says the legs are worth now
      (Black-Scholes, from ``black_scholes.bs_price``). Long legs count
      positive, short legs negative.
    * P&L: value minus what was paid at entry. It always uses the legs' stored
      entry premiums, which no scenario changes (legs are immutable).
          net_premium      = -sum(sign x qty x mult x premium)  (> 0 credit, < 0 debit)
          P&L at expiry    =  sum(sign x qty x mult x payoff(S_T)) + net_premium
          mark-to-market   =  sum(sign x qty x mult x BS price)   + net_premium

Max profit/loss and breakevens (exact, no plotting grid)
    At expiry the P&L f(S) is piecewise linear in S, with kinks only at the
    strikes. So on [0, infinity):
    * f is fully described by its values at the nodes {0, K_1, ..., K_n}
      plus the slope beyond the highest strike, which is
      multiplier x sum(sign x qty) over the call legs (puts are flat there).
    * max profit = +inf if that tail slope is positive, else the largest
      node value; max loss = -inf if the tail slope is negative, else the
      smallest node value. A linear piece takes its extremes at its ends.
    * Breakevens are found exactly on each linear piece: a node where f = 0,
      a sign change between two nodes (solved by linear interpolation, which
      is exact on a straight line), or a root on the tail beyond the last
      strike. If f is identically 0 on a piece, that whole interval is
      reported as a breakeven range (possibly up to +inf).
    Infinite values are kept as ``math.inf`` in Python;
    ``StrategySummary.to_dict()`` turns them into ``None`` with explicit
    ``*_unlimited`` flags, so the result is valid strict JSON.
"""

from __future__ import annotations

import math
import numbers
from dataclasses import dataclass
from typing import Callable, NamedTuple

import numpy as np
from numpy.typing import ArrayLike, NDArray

from backend.quant.black_scholes import FloatOrArray, Greeks, bs_greeks, bs_price

OPTION_TYPES = ("call", "put")
POSITIONS = ("long", "short")
DEFAULT_MULTIPLIER = 100.0

#: |P&L| at or below this fraction of the largest node P&L counts as exactly zero.
ZERO_TOLERANCE = 1e-9


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------

def _finite_real(value, name: str) -> float:
    """Return ``value`` as a float, rejecting bools, non-numbers, NaN and inf."""
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        raise ValueError(f"{name} must be a real number, got {value!r}")
    value = float(value)
    if not math.isfinite(value):
        raise ValueError(f"{name} must be finite, got {value!r}")
    return value


def _as_spot_array(spot: ArrayLike) -> NDArray[np.float64]:
    try:
        spot = np.asarray(spot, dtype=float)
    except (TypeError, ValueError):
        raise ValueError(f"spot must be numeric, got {spot!r}") from None
    if not np.all(np.isfinite(spot)) or np.any(spot < 0):
        raise ValueError("spot prices must be finite and 0 or greater")
    return spot


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class OptionLeg:
    """One option position. ``strike`` and ``premium`` are per share; ``quantity`` is in contracts."""

    option_type: str   # "call" or "put"
    position: str      # "long" or "short"
    strike: float      # > 0
    premium: float     # entry price per share, >= 0 (paid if long, received if short)
    quantity: int = 1  # number of contracts, >= 1

    def __post_init__(self) -> None:
        if self.option_type not in OPTION_TYPES:
            raise ValueError(f"option_type must be 'call' or 'put', got {self.option_type!r}")
        if self.position not in POSITIONS:
            raise ValueError(f"position must be 'long' or 'short', got {self.position!r}")
        strike = _finite_real(self.strike, "strike")
        if strike <= 0:
            raise ValueError("strike must be greater than 0")
        premium = _finite_real(self.premium, "premium")
        if premium < 0:
            raise ValueError("premium must be 0 or greater (use position='short' for a sold option)")
        q = self.quantity
        if isinstance(q, bool) or not isinstance(q, numbers.Integral) or q < 1:
            raise ValueError(f"quantity must be a whole number of contracts >= 1, got {q!r}")
        # Frozen dataclass: store normalised values via object.__setattr__.
        object.__setattr__(self, "strike", strike)
        object.__setattr__(self, "premium", premium)
        object.__setattr__(self, "quantity", int(q))

    @property
    def sign(self) -> int:
        """+1 for a long leg, -1 for a short leg."""
        return 1 if self.position == "long" else -1

    def payoff(self, spot: NDArray[np.float64]) -> NDArray[np.float64]:
        """Per-share value at expiry: max(S - K, 0) for a call, max(K - S, 0) for a put."""
        if self.option_type == "call":
            return np.maximum(spot - self.strike, 0.0)
        return np.maximum(self.strike - spot, 0.0)


@dataclass(frozen=True)
class Strategy:
    """Option legs sharing one expiry, with an explicit contract multiplier."""

    legs: tuple[OptionLeg, ...]
    multiplier: float = DEFAULT_MULTIPLIER

    def __post_init__(self) -> None:
        try:
            legs = tuple(self.legs)
        except TypeError:
            raise ValueError("legs must be a sequence of OptionLeg objects") from None
        if not legs:
            raise ValueError("a strategy needs at least one leg")
        for leg in legs:
            if not isinstance(leg, OptionLeg):
                raise ValueError(f"every leg must be an OptionLeg, got {type(leg).__name__}")
        multiplier = _finite_real(self.multiplier, "multiplier")
        if multiplier <= 0:
            raise ValueError("multiplier must be greater than 0")
        object.__setattr__(self, "legs", legs)
        object.__setattr__(self, "multiplier", multiplier)

    def weight(self, leg: OptionLeg) -> float:
        """Signed number of shares a leg controls: sign x quantity x multiplier."""
        return leg.sign * leg.quantity * self.multiplier


class Breakevens(NamedTuple):
    """Spot prices at expiry where P&L is zero.

    ``points``: isolated breakeven prices, sorted.
    ``ranges``: closed intervals ``(low, high)`` where P&L is identically 0;
    ``high`` may be ``math.inf``.
    """

    points: list[float]
    ranges: list[tuple[float, float]]


@dataclass(frozen=True)
class StrategySummary:
    """Expiry analytics for a strategy, in position dollars (breakevens per share)."""

    net_premium: float
    max_profit: float   # may be math.inf
    max_loss: float     # lowest P&L, negative for a loss; may be -math.inf
    breakevens: list[float]
    breakeven_ranges: list[tuple[float, float]]

    def to_dict(self) -> dict:
        """JSON-safe dict: infinities become ``None`` with explicit ``*_unlimited`` flags."""

        def finite_or_none(x: float) -> float | None:
            return x if math.isfinite(x) else None

        return {
            "net_premium": self.net_premium,
            "max_profit": finite_or_none(self.max_profit),
            "max_profit_unlimited": math.isinf(self.max_profit),
            "max_loss": finite_or_none(self.max_loss),
            "max_loss_unlimited": math.isinf(self.max_loss),
            "breakevens": list(self.breakevens),
            "breakeven_ranges": [[low, finite_or_none(high)] for low, high in self.breakeven_ranges],
        }


# ---------------------------------------------------------------------------
# Premiums and P&L
# ---------------------------------------------------------------------------

def net_premium(strategy: Strategy) -> float:
    """Cash flow at entry: > 0 net credit received, < 0 net debit paid."""
    return -sum(strategy.weight(leg) * leg.premium for leg in strategy.legs)


def expiry_pnl_by_leg(strategy: Strategy, spot: ArrayLike) -> NDArray[np.float64]:
    """P&L of each leg at expiry, shape ``(n_legs, *spot.shape)``.

    Leg P&L = sign x qty x multiplier x (payoff(S_T) - premium).
    """
    spot = _as_spot_array(spot)
    return np.stack([
        strategy.weight(leg) * (leg.payoff(spot) - leg.premium) for leg in strategy.legs
    ])


def expiry_pnl(strategy: Strategy, spot: ArrayLike) -> FloatOrArray:
    """Total P&L at expiry for each spot price (float for a scalar spot)."""
    total = expiry_pnl_by_leg(strategy, spot).sum(axis=0)
    return float(total) if total.ndim == 0 else total


def _leg_model_values(strategy, spot, T, r, sigma) -> NDArray[np.float64]:
    """Black-Scholes value of each leg per share, unsigned, shape ``(n_legs, ...)``."""
    return np.stack([
        np.asarray(bs_price(spot, leg.strike, T, r, sigma, leg.option_type))
        for leg in strategy.legs
    ])


def position_value(strategy: Strategy, spot: ArrayLike, T: ArrayLike,
                   r: ArrayLike, sigma: ArrayLike) -> FloatOrArray:
    """Theoretical (Black-Scholes) value of the position: sum(sign x qty x mult x price).

    This is a value, not a P&L: it ignores entry premiums.
    """
    weights = np.array([strategy.weight(leg) for leg in strategy.legs])
    values = _leg_model_values(strategy, spot, T, r, sigma)
    total = np.tensordot(weights, values, axes=1)
    return float(total) if total.ndim == 0 else total


def mark_to_market_pnl_by_leg(strategy: Strategy, spot: ArrayLike, T: ArrayLike,
                              r: ArrayLike, sigma: ArrayLike) -> NDArray[np.float64]:
    """Each leg's theoretical P&L before expiry: sign x qty x mult x (BS price - premium).

    ``T`` is the time remaining to the shared expiry in the scenario.
    """
    values = _leg_model_values(strategy, spot, T, r, sigma)
    return np.stack([
        strategy.weight(leg) * (value - leg.premium)
        for leg, value in zip(strategy.legs, values)
    ])


def mark_to_market_pnl(strategy: Strategy, spot: ArrayLike, T: ArrayLike,
                       r: ArrayLike, sigma: ArrayLike) -> FloatOrArray:
    """Total theoretical P&L before expiry = position value + net premium."""
    total = mark_to_market_pnl_by_leg(strategy, spot, T, r, sigma).sum(axis=0)
    return float(total) if total.ndim == 0 else total


def position_greeks(strategy: Strategy, spot: ArrayLike, T: ArrayLike,
                    r: ArrayLike, sigma: ArrayLike) -> Greeks:
    """Position Greeks = sum(sign x qty x mult x leg Greek).

    Units follow ``bs_greeks`` scaled to the position: delta in $ per $1 move
    in the underlying (equivalently, shares), theta in $ per calendar day,
    vega and rho in $ per 1 percentage point.
    """
    totals = {name: 0.0 for name in Greeks._fields}
    for leg in strategy.legs:
        leg_greeks = bs_greeks(spot, leg.strike, T, r, sigma, leg.option_type)
        for name in Greeks._fields:
            totals[name] = totals[name] + strategy.weight(leg) * getattr(leg_greeks, name)
    return Greeks(**totals)


# ---------------------------------------------------------------------------
# Exact expiry analytics (piecewise-linear payoff)
# ---------------------------------------------------------------------------

def _expiry_nodes(strategy: Strategy) -> NDArray[np.float64]:
    """Kinks of the expiry P&L on [0, inf): 0 and every distinct strike, sorted."""
    return np.unique([0.0] + [leg.strike for leg in strategy.legs])


def _tail_slope(strategy: Strategy) -> float:
    """d(P&L)/dS for S above the highest strike: only calls contribute.

    Computed as multiplier x (integer sum) so cancelling legs give exactly 0.
    """
    net_calls = sum(leg.sign * leg.quantity for leg in strategy.legs if leg.option_type == "call")
    return strategy.multiplier * net_calls


def max_profit_and_loss(strategy: Strategy) -> tuple[float, float]:
    """Exact ``(max_profit, max_loss)`` of the expiry P&L over all S >= 0.

    Unbounded results are ``math.inf`` / ``-math.inf``. ``max_loss`` is the
    lowest P&L, so a loss is a negative number.
    """
    values = expiry_pnl(strategy, _expiry_nodes(strategy))
    slope = _tail_slope(strategy)
    max_profit = math.inf if slope > 0 else float(np.max(values))
    max_loss = -math.inf if slope < 0 else float(np.min(values))
    return max_profit, max_loss


def _merge_ranges(ranges: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Join intervals that touch, e.g. (0, 90) and (90, 100) -> (0, 100)."""
    merged: list[tuple[float, float]] = []
    for low, high in sorted(ranges):
        if merged and low <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], high))
        else:
            merged.append((low, high))
    return merged


def find_breakevens(strategy: Strategy) -> Breakevens:
    """Exact breakeven prices of the expiry P&L (see the module docstring)."""
    nodes = _expiry_nodes(strategy)
    values = np.asarray(expiry_pnl(strategy, nodes))
    slope = _tail_slope(strategy)
    tolerance = ZERO_TOLERANCE * max(1.0, float(np.max(np.abs(values))))
    is_zero = np.abs(values) <= tolerance

    points = [float(x) for x in nodes[is_zero]]
    ranges = []

    # Linear pieces between consecutive nodes.
    for i in range(len(nodes) - 1):
        a, b, fa, fb = nodes[i], nodes[i + 1], values[i], values[i + 1]
        if is_zero[i] and is_zero[i + 1]:
            ranges.append((float(a), float(b)))
        elif not is_zero[i] and not is_zero[i + 1] and fa * fb < 0:
            points.append(float(a - fa * (b - a) / (fb - fa)))

    # Tail beyond the highest strike: f(S) = f_last + slope x (S - last).
    last, f_last = nodes[-1], values[-1]
    if is_zero[-1] and slope == 0:
        ranges.append((float(last), math.inf))
    elif not is_zero[-1] and f_last * slope < 0:
        points.append(float(last - f_last / slope))

    ranges = _merge_ranges(ranges)
    points = sorted(
        p for p in set(points) if not any(low <= p <= high for low, high in ranges)
    )
    return Breakevens(points, ranges)


def summarize(strategy: Strategy) -> StrategySummary:
    """Net premium, exact max profit/loss and breakevens of a strategy at expiry."""
    max_profit, max_loss = max_profit_and_loss(strategy)
    breakevens = find_breakevens(strategy)
    return StrategySummary(
        net_premium=net_premium(strategy),
        max_profit=max_profit,
        max_loss=max_loss,
        breakevens=breakevens.points,
        breakeven_ranges=breakevens.ranges,
    )


# ---------------------------------------------------------------------------
# Presets
# ---------------------------------------------------------------------------

def priced_leg(option_type: str, position: str, strike: float,
               S: float, T: float, r: float, sigma: float, quantity: int = 1) -> OptionLeg:
    """A leg whose entry premium is its Black-Scholes price at the given market inputs."""
    premium = bs_price(S, strike, T, r, sigma, option_type)
    return OptionLeg(option_type, position, strike, premium, quantity)


def _require_increasing(**strikes: float) -> None:
    """Raise unless the strikes, in the order given, are strictly increasing."""
    names, values = list(strikes), list(strikes.values())
    for i in range(len(values) - 1):
        if not values[i] < values[i + 1]:
            raise ValueError(
                f"strikes must satisfy {' < '.join(names)}, got "
                + ", ".join(f"{n}={v}" for n, v in strikes.items())
            )


def long_call(S, T, r, sigma, strike, quantity=1, multiplier=DEFAULT_MULTIPLIER) -> Strategy:
    """Buy one call. Bullish; risk limited to the premium."""
    return Strategy([priced_leg("call", "long", strike, S, T, r, sigma, quantity)], multiplier)


def long_put(S, T, r, sigma, strike, quantity=1, multiplier=DEFAULT_MULTIPLIER) -> Strategy:
    """Buy one put. Bearish; risk limited to the premium."""
    return Strategy([priced_leg("put", "long", strike, S, T, r, sigma, quantity)], multiplier)


def bull_call_spread(S, T, r, sigma, lower_strike, upper_strike,
                     quantity=1, multiplier=DEFAULT_MULTIPLIER) -> Strategy:
    """Buy a call at the lower strike, sell a call at the upper strike (net debit)."""
    _require_increasing(lower_strike=lower_strike, upper_strike=upper_strike)
    return Strategy([
        priced_leg("call", "long", lower_strike, S, T, r, sigma, quantity),
        priced_leg("call", "short", upper_strike, S, T, r, sigma, quantity),
    ], multiplier)


def bear_put_spread(S, T, r, sigma, lower_strike, upper_strike,
                    quantity=1, multiplier=DEFAULT_MULTIPLIER) -> Strategy:
    """Buy a put at the upper strike, sell a put at the lower strike (net debit)."""
    _require_increasing(lower_strike=lower_strike, upper_strike=upper_strike)
    return Strategy([
        priced_leg("put", "long", upper_strike, S, T, r, sigma, quantity),
        priced_leg("put", "short", lower_strike, S, T, r, sigma, quantity),
    ], multiplier)


def long_straddle(S, T, r, sigma, strike, quantity=1, multiplier=DEFAULT_MULTIPLIER) -> Strategy:
    """Buy a call and a put at the same strike. Profits from a large move either way."""
    return Strategy([
        priced_leg("call", "long", strike, S, T, r, sigma, quantity),
        priced_leg("put", "long", strike, S, T, r, sigma, quantity),
    ], multiplier)


def long_strangle(S, T, r, sigma, put_strike, call_strike,
                  quantity=1, multiplier=DEFAULT_MULTIPLIER) -> Strategy:
    """Buy an out-of-the-money put and call (put strike < call strike)."""
    _require_increasing(put_strike=put_strike, call_strike=call_strike)
    return Strategy([
        priced_leg("put", "long", put_strike, S, T, r, sigma, quantity),
        priced_leg("call", "long", call_strike, S, T, r, sigma, quantity),
    ], multiplier)


def iron_condor(S, T, r, sigma, long_put_strike, short_put_strike, short_call_strike,
                long_call_strike, quantity=1, multiplier=DEFAULT_MULTIPLIER) -> Strategy:
    """Sell a put spread and a call spread around the spot (net credit, limited risk)."""
    _require_increasing(long_put_strike=long_put_strike, short_put_strike=short_put_strike,
                        short_call_strike=short_call_strike, long_call_strike=long_call_strike)
    return Strategy([
        priced_leg("put", "long", long_put_strike, S, T, r, sigma, quantity),
        priced_leg("put", "short", short_put_strike, S, T, r, sigma, quantity),
        priced_leg("call", "short", short_call_strike, S, T, r, sigma, quantity),
        priced_leg("call", "long", long_call_strike, S, T, r, sigma, quantity),
    ], multiplier)


def _strike(x: float) -> float:
    """Remove floating-point noise from a computed strike (e.g. 94.99999999999999 -> 95.0)."""
    return round(x, 8)


# name -> (builder, default strikes as a function of spot S and width w)
_PRESETS: dict[str, tuple[Callable[..., Strategy], Callable[[float, float], dict]]] = {
    "long_call": (long_call, lambda S, w: {"strike": _strike(S)}),
    "long_put": (long_put, lambda S, w: {"strike": _strike(S)}),
    "bull_call_spread": (bull_call_spread, lambda S, w: {
        "lower_strike": _strike(S * (1 - w)), "upper_strike": _strike(S * (1 + w))}),
    "bear_put_spread": (bear_put_spread, lambda S, w: {
        "lower_strike": _strike(S * (1 - w)), "upper_strike": _strike(S * (1 + w))}),
    "long_straddle": (long_straddle, lambda S, w: {"strike": _strike(S)}),
    "long_strangle": (long_strangle, lambda S, w: {
        "put_strike": _strike(S * (1 - w)), "call_strike": _strike(S * (1 + w))}),
    "iron_condor": (iron_condor, lambda S, w: {
        "long_put_strike": _strike(S * (1 - 2 * w)), "short_put_strike": _strike(S * (1 - w)),
        "short_call_strike": _strike(S * (1 + w)), "long_call_strike": _strike(S * (1 + 2 * w))}),
}

PRESET_NAMES: tuple[str, ...] = tuple(_PRESETS)


def build_preset(name: str, S: float, T: float, r: float, sigma: float, *,
                 width: float = 0.05, quantity: int = 1,
                 multiplier: float = DEFAULT_MULTIPLIER) -> Strategy:
    """Build a preset with strikes placed relative to spot.

    ``width`` is the strike spacing as a fraction of spot (0.05 -> strikes at
    S x (1 +/- 0.05), and S x (1 +/- 0.10) for the iron condor's wings).
    Single-strike presets are at the money. For custom strikes call the
    preset function (e.g. ``iron_condor``) directly. Entry premiums are the
    Black-Scholes prices at (S, T, r, sigma).
    """
    if name not in _PRESETS:
        raise ValueError(f"unknown preset {name!r}; choose one of {', '.join(PRESET_NAMES)}")
    width = _finite_real(width, "width")
    if not 0 < width < 0.5:
        raise ValueError("width must be between 0 and 0.5 (exclusive)")
    builder, default_strikes = _PRESETS[name]
    return builder(S, T, r, sigma, **default_strikes(S, width),
                   quantity=quantity, multiplier=multiplier)


# ---------------------------------------------------------------------------
# Plotting support
# ---------------------------------------------------------------------------

def plot_spot_grid(strategy: Strategy, spot: float, points: int = 301,
                   padding: float = 0.25) -> NDArray[np.float64]:
    """Spot prices for drawing a P&L chart (display only; never used for max/min/breakevens).

    Covers the spot, every strike and every finite breakeven with ``padding``
    (as a fraction) on each side, and includes those prices exactly so kinks
    and zero crossings are drawn sharply.
    """
    spot = _finite_real(spot, "spot")
    if spot <= 0:
        raise ValueError("spot must be greater than 0")
    if isinstance(points, bool) or not isinstance(points, numbers.Integral) or points < 2:
        raise ValueError("points must be a whole number >= 2")
    breakevens = find_breakevens(strategy)
    anchors = [spot] + [leg.strike for leg in strategy.legs] + breakevens.points
    low = max(min(anchors) * (1 - padding), 1e-6)
    high = max(anchors) * (1 + padding)
    grid = np.concatenate([np.linspace(low, high, points), anchors])
    return np.unique(grid[(grid >= low) & (grid <= high)])
