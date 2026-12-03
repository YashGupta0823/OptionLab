"""Flask application: HTTP routes only.

Each route: parse JSON -> validate (backend.quant.validation) -> call the
quant engines -> convert NumPy arrays to lists -> return JSON. No financial
formulas live here.

Run locally:  python -m backend.app   (serves the API and the frontend on
http://127.0.0.1:5050). In production: gunicorn backend.app:app
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

import numpy as np
from flask import Flask, jsonify, request, send_from_directory
from flask.json.provider import DefaultJSONProvider
from werkzeug.exceptions import HTTPException

from backend.quant import validation as v
from backend.quant.black_scholes import bs_greeks, bs_price
from backend.quant.monte_carlo import (
    histogram,
    path_percentiles,
    risk_metrics,
    simulate_gbm_paths,
    strategy_pnl_distribution,
)
from backend.quant.strategies import (
    PRESET_NAMES,
    Strategy,
    build_preset,
    expiry_pnl,
    find_breakevens,
    mark_to_market_pnl,
    plot_spot_grid,
    position_greeks,
    position_value,
    summarize,
)

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
DEFAULT_PORT = 5050  # 5000 is taken by AirPlay Receiver on macOS
DEFAULT_ALLOWED_ORIGINS = (
    "http://localhost:5050,http://127.0.0.1:5050,"
    "http://localhost:8000,http://127.0.0.1:8000"
)
# Scripts only from this origin and the pinned Plotly CDN file (which also has
# an integrity hash in index.html). Inline styles are needed by Plotly.
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self' https://cdn.plot.ly; "
    "style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; "
    "frame-ancestors 'none'; base-uri 'self'; form-action 'none'"
)
SAMPLE_PATHS = 40  # paths returned for plotting; statistics use all paths

PRESET_INFO = {
    "long_call": ("Long call", "Buy a call. Bullish, risk limited to the premium."),
    "long_put": ("Long put", "Buy a put. Bearish, risk limited to the premium."),
    "bull_call_spread": ("Bull call spread", "Buy lower-strike call, sell higher-strike call."),
    "bear_put_spread": ("Bear put spread", "Buy higher-strike put, sell lower-strike put."),
    "long_straddle": ("Long straddle", "Buy call and put at the same strike. Long volatility."),
    "long_strangle": ("Long strangle", "Buy OTM put and OTM call. Cheaper long volatility."),
    "iron_condor": ("Iron condor", "Sell a put spread and a call spread. Short volatility, capped risk."),
}

log = logging.getLogger(__name__)


class StrictJSONProvider(DefaultJSONProvider):
    """Refuse to emit NaN/Infinity, which are not valid JSON."""

    def dumps(self, obj, **kwargs):
        kwargs.setdefault("allow_nan", False)
        return super().dumps(obj, **kwargs)


def _list(values) -> list:
    return np.asarray(values, dtype=float).tolist()


def _greeks_dict(greeks) -> dict:
    return {name: float(value) for name, value in greeks._asdict().items()}


# ---------------------------------------------------------------------------
# Request helpers (premiums, strategies)
# ---------------------------------------------------------------------------

def _resolve_premiums(leg_dicts: list[dict], market: dict) -> list[dict]:
    """Fill in missing premiums with the Black-Scholes price at the current inputs.

    Legs that already carry a premium keep it unchanged: a scenario never
    re-prices an existing entry.
    """
    resolved = []
    for leg in leg_dicts:
        leg = dict(leg)
        if leg["premium"] is None:
            leg["premium"] = float(bs_price(market["S"], leg["strike"], market["T"],
                                            market["r"], market["sigma"], leg["option_type"]))
        resolved.append(leg)
    return resolved


def _strategy_from_request(data: dict, market: dict, *, required: bool = True):
    leg_dicts = v.legs(data, required=required)
    if not leg_dicts:
        return None, []
    leg_dicts = _resolve_premiums(leg_dicts, market)
    return Strategy(v.to_option_legs(leg_dicts), v.multiplier(data)), leg_dicts


def _body() -> dict:
    data = request.get_json(silent=True)
    if data is None:
        raise v.ValidationError("body", "request body must be valid JSON with Content-Type application/json")
    return v.require_object(data)


# ---------------------------------------------------------------------------
# Application factory
# ---------------------------------------------------------------------------

def create_app() -> Flask:
    # static_folder=None: a catch-all static route would turn API 405s into 404s.
    app = Flask(__name__, static_folder=None)
    app.json = StrictJSONProvider(app)
    app.config["MAX_CONTENT_LENGTH"] = 64 * 1024  # requests are tiny; reject large bodies

    allowed_origins = {
        o.strip() for o in os.environ.get("ALLOWED_ORIGINS", DEFAULT_ALLOWED_ORIGINS).split(",")
        if o.strip()
    }

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault("Content-Security-Policy", CONTENT_SECURITY_POLICY)
        return response

    @app.after_request
    def add_cors_headers(response):
        origin = request.headers.get("Origin")
        if origin and (origin in allowed_origins or "*" in allowed_origins):
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
            response.headers["Access-Control-Allow-Headers"] = "Content-Type"
            response.headers["Access-Control-Max-Age"] = "600"
        response.headers.add("Vary", "Origin")
        return response

    # --- errors ------------------------------------------------------------

    @app.errorhandler(v.ValidationError)
    def handle_validation_error(exc: v.ValidationError):
        return jsonify(error=str(exc), field=exc.field), 400

    @app.errorhandler(ValueError)
    def handle_value_error(exc: ValueError):
        # The quant engines raise ValueError only for invalid inputs. Logged so
        # that an unexpected ValueError (a bug) is still visible in server logs.
        log.warning("Rejected request with ValueError: %s", exc)
        return jsonify(error=str(exc)), 400

    @app.errorhandler(HTTPException)
    def handle_http_error(exc: HTTPException):
        return jsonify(error=exc.description), exc.code

    @app.errorhandler(Exception)
    def handle_unexpected(exc: Exception):
        log.exception("Unhandled error")
        return jsonify(error="Internal error"), 500

    # --- frontend (local development convenience) ----------------------------

    @app.get("/")
    def index():
        return send_from_directory(FRONTEND_DIR, "index.html")

    @app.get("/<any(css, js):folder>/<path:filename>")
    def frontend_asset(folder: str, filename: str):
        return send_from_directory(FRONTEND_DIR / folder, filename)

    # --- API ------------------------------------------------------------------

    @app.get("/api/health")
    def health():
        return jsonify(status="ok")

    @app.post("/api/price")
    def price():
        data = _body()
        market = v.market_inputs(data)
        K = v.number(data, "K", v.PRICE_RANGE)
        chart_type = v.choice(data, "chart_option_type", ("call", "put"), default="call")
        args = (market["S"], K, market["T"], market["r"], market["sigma"])

        quotes = {
            option_type: {
                "price": float(bs_price(*args, option_type)),
                "greeks": _greeks_dict(bs_greeks(*args, option_type)),
            }
            for option_type in ("call", "put")
        }
        # P&L of buying one option at today's model price, per share.
        leg = {"option_type": chart_type, "position": "long", "strike": K, "quantity": 1,
               "premium": quotes[chart_type]["price"]}
        strategy = Strategy(v.to_option_legs([leg]), multiplier=1)
        grid = plot_spot_grid(strategy, market["S"])
        return jsonify(
            **quotes,
            chart={
                "option_type": chart_type,
                "premium": leg["premium"],
                "breakevens": find_breakevens(strategy).points,
                "spot_grid": _list(grid),
                "pnl_expiry": _list(expiry_pnl(strategy, grid)),
                "pnl_today": _list(mark_to_market_pnl(strategy, grid, market["T"],
                                                      market["r"], market["sigma"])),
            },
        )

    @app.get("/api/strategies/presets")
    def presets():
        return jsonify(presets=[
            {"name": name, "label": PRESET_INFO[name][0], "description": PRESET_INFO[name][1]}
            for name in PRESET_NAMES
        ])

    @app.post("/api/strategy/preset")
    def preset():
        data = _body()
        market = v.market_inputs(data)
        req = v.preset_request(data)
        strategy = build_preset(req["name"], **market, width=req["width"],
                                quantity=req["quantity"], multiplier=v.multiplier(data))
        return jsonify(
            name=req["name"],
            multiplier=strategy.multiplier,
            legs=[{"option_type": leg.option_type, "position": leg.position, "strike": leg.strike,
                   "quantity": leg.quantity, "premium": leg.premium} for leg in strategy.legs],
        )

    @app.post("/api/strategy/payoff")
    def payoff():
        data = _body()
        market = v.market_inputs(data)
        strategy, leg_dicts = _strategy_from_request(data, market)
        grid = plot_spot_grid(strategy, market["S"])
        scenario = (market["T"], market["r"], market["sigma"])
        model_prices = [float(bs_price(market["S"], leg.strike, *scenario, leg.option_type))
                         for leg in strategy.legs]
        return jsonify(
            legs=leg_dicts,
            model_prices=model_prices,  # per share, at the scenario inputs (not entry premiums)
            multiplier=strategy.multiplier,
            spot_grid=_list(grid),
            pnl_expiry=_list(expiry_pnl(strategy, grid)),
            pnl_today=_list(mark_to_market_pnl(strategy, grid, *scenario)),
            current={
                "spot": market["S"],
                "position_value": float(position_value(strategy, market["S"], *scenario)),
                "pnl_today": float(mark_to_market_pnl(strategy, market["S"], *scenario)),
            },
            summary=summarize(strategy).to_dict(),
            greeks=_greeks_dict(position_greeks(strategy, market["S"], *scenario)),
        )

    @app.post("/api/strategy/scenario")
    def scenario():
        """Mark-to-market P&L over a grid of spot shocks x volatilities (heatmap)."""
        data = _body()
        market = v.market_inputs(data)
        strategy, _ = _strategy_from_request(data, market)
        spot_shift = v.number(data, "spot_range", (0.01, 0.9), default=0.2)
        size = v.integer(data, "grid_size", v.GRID_SIZE_RANGE, default=21)
        spots = market["S"] * np.linspace(1 - spot_shift, 1 + spot_shift, size)
        vols = np.linspace(max(0.01, market["sigma"] * 0.5), market["sigma"] * 1.5, size)
        pnl = mark_to_market_pnl(strategy, spots[None, :], market["T"], market["r"], vols[:, None])
        return jsonify(spots=_list(spots), vols=_list(vols), pnl=np.asarray(pnl).tolist())

    @app.post("/api/simulate")
    def simulate():
        data = _body()
        market = v.market_inputs(data, require_positive_T=True)
        settings = v.simulation_settings(data)
        strategy, leg_dicts = _strategy_from_request(data, market, required=False)

        sim = simulate_gbm_paths(market["S"], market["T"], market["r"], market["sigma"],
                                 settings["n_paths"], settings["n_steps"],
                                 seed=settings["seed"], drift=settings["drift"])
        terminal = sim.terminal_prices
        result = {
            "drift": sim.drift,
            "drift_assumption": sim.drift_assumption,
            "n_paths": settings["n_paths"],
            "n_steps": settings["n_steps"],
            "seed": settings["seed"],
            "time_days": _list(sim.time_grid * 365.0),
            "sample_paths": sim.paths[:SAMPLE_PATHS].tolist(),
            "percentiles": {f"p{p}": _list(row) for p, row in path_percentiles(sim.paths).items()},
            "terminal": {
                "mean": float(terminal.mean()),
                "std": float(terminal.std(ddof=1)),
                "p5": float(np.percentile(terminal, 5)),
                "p95": float(np.percentile(terminal, 95)),
                "histogram": histogram(terminal),
            },
            "strategy": None,
        }
        if strategy is not None:
            pnl = strategy_pnl_distribution(strategy, terminal)
            metrics = risk_metrics(pnl, confidence=0.95)
            result["strategy"] = {
                "legs": leg_dicts,
                "multiplier": strategy.multiplier,
                **{k: float(val) for k, val in metrics.__dict__.items()},
                "histogram": histogram(pnl),
            }
        return jsonify(result)

    return app


app = create_app()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", DEFAULT_PORT))
    print(f"OptionLab running at http://127.0.0.1:{port}")
    app.run(host="127.0.0.1", port=port, debug=os.environ.get("FLASK_DEBUG") == "1")
