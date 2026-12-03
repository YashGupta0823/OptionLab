"""Integration tests for the Flask API (backend/app.py) using Flask's test client."""

import json
import math

import pytest

from backend.app import create_app
from backend.quant.black_scholes import call_price, put_price

MARKET = {"S": 100, "T": 0.25, "r": 0.05, "sigma": 0.2}
BULL_CALL = [
    {"option_type": "call", "position": "long", "strike": 95, "quantity": 1},
    {"option_type": "call", "position": "short", "strike": 105, "quantity": 1},
]


@pytest.fixture
def client():
    app = create_app()
    app.config["TESTING"] = True
    return app.test_client()


def post(client, url, body, **kwargs):
    response = client.post(url, json=body, **kwargs)
    # Every response must be strict JSON (no NaN / Infinity tokens)
    json.loads(response.get_data(as_text=True), parse_constant=lambda c: pytest.fail(f"non-JSON {c}"))
    return response


def test_health(client):
    response = client.get("/api/health")
    assert response.status_code == 200 and response.get_json() == {"status": "ok"}


def test_frontend_is_served(client):
    for path, marker in [("/", b"<!DOCTYPE html>"), ("/css/styles.css", b""), ("/js/api.js", b"")]:
        response = client.get(path)
        assert response.status_code == 200 and marker in response.data
        response.close()  # file responses are streamed; close to release the handle
    response = client.get("/js/../../backend/app.py")
    assert response.status_code == 404  # no path traversal out of frontend/
    response.close()


def test_price_matches_spec_example(client):
    response = post(client, "/api/price", {**MARKET, "K": 100})
    assert response.status_code == 200
    data = response.get_json()
    assert data["call"]["price"] == pytest.approx(4.6150, abs=1e-4)
    assert data["put"]["price"] == pytest.approx(put_price(100, 100, 0.25, 0.05, 0.2))
    assert data["call"]["greeks"]["delta"] == pytest.approx(0.5695, abs=1e-4)
    assert set(data["put"]["greeks"]) == {"delta", "gamma", "theta", "vega", "rho"}
    chart = data["chart"]
    assert chart["option_type"] == "call"
    assert len(chart["spot_grid"]) == len(chart["pnl_expiry"]) == len(chart["pnl_today"])
    # Long call bought at the model price: P&L today at the current spot is zero
    i = chart["spot_grid"].index(100.0)
    assert chart["pnl_today"][i] == pytest.approx(0, abs=1e-9)
    assert chart["breakevens"] == [pytest.approx(100 + data["call"]["price"])]


def test_price_at_expiry_has_no_nan(client):
    response = post(client, "/api/price", {**MARKET, "T": 0, "K": 100, "chart_option_type": "put"})
    assert response.status_code == 200
    assert response.get_json()["call"]["greeks"]["delta"] == 0.5


def test_presets_list(client):
    data = client.get("/api/strategies/presets").get_json()
    assert len(data["presets"]) == 7
    assert {"name", "label", "description"} <= set(data["presets"][0])


def test_build_preset_returns_priced_legs(client):
    response = post(client, "/api/strategy/preset", {**MARKET, "name": "iron_condor", "width": 0.05})
    assert response.status_code == 200
    legs = response.get_json()["legs"]
    assert [leg["strike"] for leg in legs] == [90, 95, 105, 110]
    assert all(leg["premium"] > 0 for leg in legs)


def test_payoff_bull_call_spread(client):
    data = post(client, "/api/strategy/payoff", {**MARKET, "legs": BULL_CALL, "multiplier": 1}).get_json()
    debit = call_price(100, 95, 0.25, 0.05, 0.2) - call_price(100, 105, 0.25, 0.05, 0.2)
    s = data["summary"]
    assert s["net_premium"] == pytest.approx(-debit)
    assert s["max_profit"] == pytest.approx(10 - debit)
    assert s["max_loss"] == pytest.approx(-debit)
    assert s["breakevens"] == [pytest.approx(95 + debit)]
    assert data["legs"][0]["premium"] == pytest.approx(call_price(100, 95, 0.25, 0.05, 0.2))
    assert set(data["greeks"]) == {"delta", "gamma", "theta", "vega", "rho"}
    assert data["current"]["pnl_today"] == pytest.approx(0, abs=1e-9)


def test_payoff_keeps_given_entry_premiums_when_scenario_changes(client):
    legs = [{**leg, "premium": p} for leg, p in zip(BULL_CALL, [7.0, 2.0])]
    a = post(client, "/api/strategy/payoff", {**MARKET, "legs": legs}).get_json()
    b = post(client, "/api/strategy/payoff", {**MARKET, "sigma": 0.5, "S": 110, "legs": legs}).get_json()
    assert [leg["premium"] for leg in a["legs"]] == [7.0, 2.0] == [leg["premium"] for leg in b["legs"]]
    assert a["summary"]["net_premium"] == b["summary"]["net_premium"] == pytest.approx(-500.0)
    assert a["current"]["pnl_today"] != b["current"]["pnl_today"]
    # Model value moves with the scenario while the entry premium does not
    assert b["model_prices"][0] == pytest.approx(call_price(110, 95, 0.25, 0.05, 0.5))


def test_unlimited_values_are_null_with_flags(client):
    legs = [{"option_type": "call", "position": "short", "strike": 100, "premium": 5.0}]
    s = post(client, "/api/strategy/payoff", {**MARKET, "legs": legs}).get_json()["summary"]
    assert s["max_loss"] is None and s["max_loss_unlimited"] is True
    assert s["max_profit"] == pytest.approx(500.0)


def test_breakeven_range_to_infinity_is_json_safe(client):
    legs = [{"option_type": "call", "position": "long", "strike": 100, "premium": 2.0},
            {"option_type": "call", "position": "short", "strike": 100, "premium": 2.0}]
    s = post(client, "/api/strategy/payoff", {**MARKET, "legs": legs}).get_json()["summary"]
    assert s["breakeven_ranges"] == [[0.0, None]]


def test_scenario_heatmap_shape(client):
    data = post(client, "/api/strategy/scenario",
                {**MARKET, "legs": BULL_CALL, "grid_size": 11}).get_json()
    assert len(data["spots"]) == 11 and len(data["vols"]) == 11
    assert len(data["pnl"]) == 11 and len(data["pnl"][0]) == 11


def test_simulate_with_strategy(client):
    body = {**MARKET, "n_paths": 2000, "n_steps": 20, "seed": 42, "legs": BULL_CALL}
    data = post(client, "/api/simulate", body).get_json()
    assert data["drift_assumption"] == "risk_neutral" and data["drift"] == 0.05
    assert len(data["time_days"]) == 21 and len(data["sample_paths"]) == 40
    st = data["strategy"]
    assert st["cvar"] <= st["var"] <= st["expected_pnl"]
    assert 0 <= st["prob_profit"] <= 1
    p = st["prob_profit"]
    assert st["prob_profit_std_error"] == pytest.approx(math.sqrt(p * (1 - p) / 2000))
    assert sum(st["histogram"]["counts"]) == 2000
    # Same seed -> identical results
    assert post(client, "/api/simulate", body).get_json() == data


def test_simulate_user_drift_and_no_strategy(client):
    data = post(client, "/api/simulate", {**MARKET, "n_paths": 500, "n_steps": 10,
                                          "seed": 1, "drift": 0.12}).get_json()
    assert data["drift_assumption"] == "user_drift" and data["drift"] == 0.12
    assert data["strategy"] is None


@pytest.mark.parametrize(
    "url, body, field",
    [
        ("/api/price", {**MARKET}, "K"),
        ("/api/price", {**MARKET, "K": 100, "S": -1}, "S"),
        ("/api/price", {**MARKET, "K": 100, "sigma": 0}, "sigma"),
        ("/api/price", {**MARKET, "K": 100, "T": 6}, "T"),
        ("/api/price", {**MARKET, "K": 100, "r": "5%"}, "r"),
        ("/api/strategy/payoff", {**MARKET, "legs": []}, "legs"),
        ("/api/strategy/payoff", {**MARKET, "legs": BULL_CALL * 5}, "legs"),
        ("/api/strategy/payoff", {**MARKET, "legs": [{**BULL_CALL[0], "position": "buy"}]},
         "legs[0].position"),
        ("/api/strategy/payoff", {**MARKET, "legs": [{**BULL_CALL[0], "quantity": 1.5}]},
         "legs[0].quantity"),
        ("/api/strategy/payoff", {**MARKET, "legs": [{**BULL_CALL[0], "premium": -1}]},
         "legs[0].premium"),
        ("/api/strategy/payoff", {**MARKET, "legs": BULL_CALL, "multiplier": 0}, "multiplier"),
        ("/api/strategy/preset", {**MARKET, "name": "butterfly"}, "name"),
        ("/api/simulate", {**MARKET, "T": 0}, "T"),
        ("/api/simulate", {**MARKET, "n_paths": 50000}, "n_paths"),
        ("/api/simulate", {**MARKET, "n_paths": 10000, "n_steps": 365}, "n_paths"),
        ("/api/simulate", {**MARKET, "seed": -3}, "seed"),
        ("/api/simulate", {**MARKET, "drift": 2}, "drift"),
    ],
)
def test_validation_errors_name_the_field(client, url, body, field):
    response = post(client, url, body)
    assert response.status_code == 400
    data = response.get_json()
    assert data["field"] == field and field in data["error"]


def test_malformed_json_and_non_object_body(client):
    response = client.post("/api/price", data="{not json", content_type="application/json")
    assert response.status_code == 400 and "JSON" in response.get_json()["error"]
    assert post(client, "/api/price", [1, 2, 3]).status_code == 400


def test_misordered_preset_strikes_from_engine_become_400(client):
    # Engine-level ValueError (not a ValidationError) still yields a clean 400
    response = post(client, "/api/strategy/preset", {**MARKET, "name": "iron_condor", "width": 0.6})
    assert response.status_code == 400


def test_unknown_route_and_wrong_method_return_json(client):
    assert client.get("/api/nope").status_code == 404
    response = client.get("/api/price")
    assert response.status_code == 405 and "error" in response.get_json()


def test_cors_allows_configured_origin_only(client, monkeypatch):
    ok = client.get("/api/health", headers={"Origin": "http://localhost:8000"})
    assert ok.headers["Access-Control-Allow-Origin"] == "http://localhost:8000"
    bad = client.get("/api/health", headers={"Origin": "https://evil.example"})
    assert "Access-Control-Allow-Origin" not in bad.headers

    monkeypatch.setenv("ALLOWED_ORIGINS", "https://someone.github.io")
    pages = create_app().test_client()
    preflight = pages.options("/api/price", headers={
        "Origin": "https://someone.github.io", "Access-Control-Request-Method": "POST"})
    assert preflight.status_code == 200
    assert preflight.headers["Access-Control-Allow-Origin"] == "https://someone.github.io"
    assert "POST" in preflight.headers["Access-Control-Allow-Methods"]


def test_oversized_request_rejected(client):
    response = client.post("/api/price", data="x" * 100_000, content_type="application/json")
    assert response.status_code == 413


def test_security_headers(client):
    response = client.get("/api/health")
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    csp = response.headers["Content-Security-Policy"]
    assert "script-src 'self' https://cdn.plot.ly" in csp and "frame-ancestors 'none'" in csp


def test_frontend_uses_same_origin_api_by_default():
    # Regression: the page once called http://127.0.0.1:5050 from any origin
    # other than port 5050, which breaks a single-origin Render deployment.
    from pathlib import Path
    source = (Path(__file__).resolve().parents[1] / "frontend/js/api.js").read_text()
    assert 'return ""; // same origin' in source
    assert "github.io" not in source
