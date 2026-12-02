"""Validation of JSON request bodies for the API (SPEC.md §6.3).

These functions turn an untrusted ``dict`` (parsed JSON) into clean Python
values, or raise ``ValidationError`` with a message that names the field and
the allowed range. They know nothing about Flask or HTTP; the API layer turns
``ValidationError`` into an HTTP 400 response.

The ranges are deliberately narrower than the maths allows. They keep the
inputs realistic and bound the work a single request can cause on a free
server (for example, simulation size).
"""

from __future__ import annotations

import math
import numbers
from typing import Any

from backend.quant.strategies import OPTION_TYPES, POSITIONS, PRESET_NAMES, OptionLeg

# Allowed ranges: (minimum, maximum), both inclusive unless noted.
PRICE_RANGE = (0.01, 1_000_000.0)        # S, strike
T_RANGE = (0.0, 5.0)                     # years
SIGMA_RANGE = (0.001, 5.0)               # 0.1% to 500% annual volatility
RATE_RANGE = (-0.1, 0.5)                 # r and drift
PREMIUM_RANGE = (0.0, 1_000_000.0)
MULTIPLIER_RANGE = (1.0, 10_000.0)
QUANTITY_RANGE = (1, 100)
MAX_LEGS = 8
WIDTH_RANGE = (0.01, 0.45)
N_PATHS_RANGE = (100, 10_000)
N_STEPS_RANGE = (1, 365)
MAX_PATH_POINTS = 2_000_000              # n_paths x n_steps, caps memory and CPU
SEED_RANGE = (0, 2**32 - 1)
GRID_SIZE_RANGE = (5, 41)                # heatmap axis length


class ValidationError(ValueError):
    """Invalid request input. ``field`` names the offending key."""

    def __init__(self, field: str, message: str):
        super().__init__(f"{field}: {message}")
        self.field = field
        self.message = message


def require_object(data: Any, field: str = "body") -> dict:
    if not isinstance(data, dict):
        raise ValidationError(field, "must be a JSON object")
    return data


def number(data: dict, field: str, bounds: tuple[float, float], *,
           default: Any = ..., exclusive_min: bool = False) -> float:
    """A finite number within ``bounds``. ``default=...`` means the field is required."""
    if field not in data or data[field] is None:
        if default is ...:
            raise ValidationError(field, "is required")
        return default
    value = data[field]
    if isinstance(value, bool) or not isinstance(value, numbers.Real) or not math.isfinite(value):
        raise ValidationError(field, f"must be a finite number, got {value!r}")
    low, high = bounds
    if value < low or value > high or (exclusive_min and value == low):
        low_text = f"greater than {low:g}" if exclusive_min else f"at least {low:g}"
        raise ValidationError(field, f"must be {low_text} and at most {high:g}, got {value:g}")
    return float(value)


def integer(data: dict, field: str, bounds: tuple[int, int], *, default: Any = ...) -> int:
    """A whole number within ``bounds`` (JSON 5.0 is accepted as 5)."""
    if field not in data or data[field] is None:
        if default is ...:
            raise ValidationError(field, "is required")
        return default
    value = data[field]
    if (isinstance(value, bool) or not isinstance(value, numbers.Real)
            or not math.isfinite(value) or value != int(value)):
        raise ValidationError(field, f"must be a whole number, got {value!r}")
    value = int(value)
    if not bounds[0] <= value <= bounds[1]:
        raise ValidationError(field, f"must be between {bounds[0]} and {bounds[1]}, got {value}")
    return value


def choice(data: dict, field: str, options: tuple[str, ...], *, default: Any = ...) -> str:
    if field not in data or data[field] is None:
        if default is ...:
            raise ValidationError(field, "is required")
        return default
    value = data[field]
    if value not in options:
        raise ValidationError(field, f"must be one of {', '.join(options)}, got {value!r}")
    return value


def market_inputs(data: dict, *, require_positive_T: bool = False) -> dict[str, float]:
    """Spot, time to expiry (years), rate and volatility shared by every endpoint."""
    return {
        "S": number(data, "S", PRICE_RANGE),
        "T": number(data, "T", T_RANGE, exclusive_min=require_positive_T),
        "r": number(data, "r", RATE_RANGE),
        "sigma": number(data, "sigma", SIGMA_RANGE),
    }


def multiplier(data: dict) -> float:
    return number(data, "multiplier", MULTIPLIER_RANGE, default=100.0)


def legs(data: dict, *, required: bool = True) -> list[dict]:
    """Validated leg dicts. ``premium`` may be missing/None (meaning "price at the model value")."""
    raw = data.get("legs")
    if raw is None and not required:
        return []
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_LEGS:
        raise ValidationError("legs", f"must be a list of 1 to {MAX_LEGS} legs")
    parsed = []
    for i, item in enumerate(raw):
        prefix = f"legs[{i}]"
        if not isinstance(item, dict):
            raise ValidationError(prefix, "must be an object")
        try:
            parsed.append({
                "option_type": choice(item, "option_type", OPTION_TYPES),
                "position": choice(item, "position", POSITIONS),
                "strike": number(item, "strike", PRICE_RANGE),
                "quantity": integer(item, "quantity", QUANTITY_RANGE, default=1),
                "premium": number(item, "premium", PREMIUM_RANGE, default=None),
            })
        except ValidationError as exc:
            raise ValidationError(f"{prefix}.{exc.field}", exc.message) from None
    return parsed


def to_option_legs(leg_dicts: list[dict]) -> list[OptionLeg]:
    """Convert validated leg dicts (all premiums resolved) into ``OptionLeg`` objects."""
    return [OptionLeg(d["option_type"], d["position"], d["strike"], d["premium"], d["quantity"])
            for d in leg_dicts]


def preset_request(data: dict) -> dict:
    return {
        "name": choice(data, "name", PRESET_NAMES),
        "width": number(data, "width", WIDTH_RANGE, default=0.05),
        "quantity": integer(data, "quantity", QUANTITY_RANGE, default=1),
    }


def simulation_settings(data: dict) -> dict:
    n_paths = integer(data, "n_paths", N_PATHS_RANGE, default=2000)
    n_steps = integer(data, "n_steps", N_STEPS_RANGE, default=63)
    if n_paths * n_steps > MAX_PATH_POINTS:
        raise ValidationError(
            "n_paths", f"n_paths x n_steps must be at most {MAX_PATH_POINTS:,} "
                       f"(got {n_paths:,} x {n_steps:,}); reduce paths or steps")
    return {
        "n_paths": n_paths,
        "n_steps": n_steps,
        "seed": integer(data, "seed", SEED_RANGE, default=None),
        "drift": number(data, "drift", RATE_RANGE, default=None),
    }
