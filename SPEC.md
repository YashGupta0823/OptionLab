# OptionLab — Technical Specification

**Status:** v1.0 — implemented and deployed at <https://optionlab-rwte.onrender.com>. Written as Draft v0.1 before any code. Sections that changed during implementation are marked *As implemented* or *Revised*.
**Purpose:** Interactive European options pricing and risk analytics web application, built for the *Effective Coding with AI* university project.

---

## 1. Goals and non-goals

### Goals
- Price European calls and puts with Black-Scholes and show the five main Greeks.
- Let a user build multi-leg strategies (or pick presets) and see their profit/loss.
- Simulate underlying price paths with Monte Carlo and summarise the risk of a position.
- Present everything in a fast, dark, "financial terminal" style interface.
- Keep every component small enough to explain line by line in a technical interview.

### Non-goals
- No live or historical market data. All inputs are entered by the user. No paid APIs, no API keys.
- No American options, early exercise, or dividends in the MVP (see §8).
- No user accounts, databases, or saved portfolios. The backend is **stateless**.
- No JavaScript framework or build step. The frontend is plain HTML/CSS/JS.

---

## 2. Architecture

```
┌──────────────────────────────┐        HTTPS / JSON        ┌───────────────────────────────┐
│  Frontend (served by Flask)  │  ───────────────────────▶  │  Backend (Render)             │
│  index.html                  │                            │  backend/app.py   (Flask)     │
│  css/styles.css              │  ◀───────────────────────  │    │ validate → call → JSON   │
│  js/main.js   UI + state     │                            │    ▼                          │
│  js/api.js    fetch wrapper  │                            │  backend/quant/  (pure maths) │
│  js/charts.js Plotly helpers │                            │    black_scholes.py           │
└──────────────────────────────┘                            │    strategies.py              │
                                                            │    monte_carlo.py             │
                                                            │    validation.py              │
                                                            └───────────────────────────────┘
```

### Layering rule (the most important design decision)
| Layer | Knows about | Must NOT know about |
|---|---|---|
| `backend/quant/*` | NumPy, SciPy, maths | Flask, HTTP, JSON |
| `backend/app.py` | Flask, `quant`, request/response shapes | Formulas |
| `frontend/js/*` | DOM, Plotly, the JSON API | Formulas |

All financial maths lives in one place (`backend/quant`), written as plain Python functions that take numbers or NumPy arrays and return numbers or arrays. This means:
- The maths can be unit-tested with pytest without starting a server.
- The Flask layer is thin and boring: parse → validate → call → serialise.
- The frontend never duplicates a formula, so there is one source of truth.

### Directory layout
```
OptionLab/
├── backend/
│   ├── app.py                 Flask routes, CORS header, error handlers
│   └── quant/
│       ├── black_scholes.py   d1/d2, call/put price, Greeks (vectorised)
│       ├── strategies.py      Leg model, payoff & P&L curves, breakevens, presets
│       ├── monte_carlo.py     GBM path simulation, terminal-distribution statistics
│       └── validation.py      Range/type checks shared by all endpoints
├── frontend/
│   ├── index.html
│   ├── css/styles.css
│   └── js/{api.js, charts.js, main.js}
├── tests/                     pytest suite (unit tests for quant, API tests for app)
├── docs/                      Screenshots, design notes, reflection
├── .github/workflows/         CI (pytest on every push / pull request)
├── SPEC.md                    This document
├── prompt_log.md              Record of prompts given to Claude Code
├── requirements.txt           Runtime dependencies (used by Render)
├── requirements-dev.txt       + pytest (used locally and in CI)
└── pytest.ini
```

### Why this architecture
| Decision | Rationale | Trade-off accepted |
|---|---|---|
| Flask (not Django/FastAPI) | Smallest framework that does the job; every line explainable. | No automatic request schema/docs (validation written by hand). |
| Maths in Python, not JS | Uses NumPy/SciPy as the brief requires; testable with pytest. | Every slider change is a network round trip; mitigated by debouncing (~150 ms). |
| Stateless JSON API | Each request carries all inputs, so no sessions/DB; trivial to deploy and test. | Strategy legs are resent on each request (payloads are tiny). |
| Vectorised NumPy functions | One `bs_price` call evaluates a whole spot grid for a P&L chart. | Must be careful with array broadcasting; covered by tests. |
| Manual CORS header (no `flask-cors`) | One `after_request` hook avoids a dependency. *Revised:* deployed as one Render service (same origin), so CORS is only needed for the optional local static server. | Allowed origins come from the `ALLOWED_ORIGINS` environment variable. |
| Vanilla JS + Plotly from CDN | No build tooling, no `node_modules`. | Must keep JS modular by convention (three files with clear roles). |
| `gunicorn` | Production WSGI server Render expects; Flask's dev server is not for production. | One extra runtime dependency. |

---

## 3. Data flow

**Example: user drags the volatility slider while viewing a bull call spread.**
1. `main.js` updates its in-memory `state` object (`S, sigma, r, T, legs[]`).
2. After a 150 ms debounce, `main.js` calls `api.strategyPayoff(state)`.
3. `api.js` sends `POST /api/strategy/payoff` with JSON.
4. `app.py` parses the body, runs `validation.py` checks (returns `400` with a message on failure).
5. `app.py` calls `strategies.payoff_curve(...)`, which calls `black_scholes.bs_price(...)` on a NumPy spot grid.
6. `app.py` converts arrays to lists and returns JSON.
7. `charts.js` redraws the Plotly figure with `Plotly.react` (updates in place, no flicker).

The Monte Carlo flow is identical, except the request is triggered by a "Run simulation" button rather than live sliders, because it is more expensive.

---

## 4. Mathematical model and assumptions

### 4.1 Black-Scholes (European, no dividends)
Assumptions: lognormal underlying (GBM), constant volatility σ and continuously-compounded risk-free rate r, no dividends, no transaction costs, continuous trading, European exercise.

$$d_1 = \frac{\ln(S/K) + (r + \tfrac12\sigma^2)T}{\sigma\sqrt{T}}, \qquad d_2 = d_1 - \sigma\sqrt{T}$$

$$C = S\,N(d_1) - K e^{-rT} N(d_2), \qquad P = K e^{-rT} N(-d_2) - S\,N(-d_1)$$

`N(·)` is the standard normal CDF (`scipy.stats.norm.cdf`), `n(·)` the PDF.

### 4.2 Greeks and reporting conventions
| Greek | Call | Put | Reported unit |
|---|---|---|---|
| Delta | N(d1) | N(d1) − 1 | per $1 move in S |
| Gamma | n(d1) / (Sσ√T) | same | per $1 move in S |
| Vega | S n(d1) √T | same | **per 1 percentage point** of σ (raw ÷ 100) |
| Theta | −S n(d1)σ/(2√T) − rKe^{−rT}N(d2) | −S n(d1)σ/(2√T) + rKe^{−rT}N(−d2) | **per calendar day** (raw ÷ 365) |
| Rho | K T e^{−rT} N(d2) | −K T e^{−rT} N(−d2) | **per 1 percentage point** of r (raw ÷ 100) |

These scaling conventions match what trading platforms display and will be stated in the UI.

### 4.3 Units and input conventions
- Time to expiry entered in **calendar days**, converted as `T = days / 365`.
- σ and r entered in **percent** in the UI, sent to the API as **decimals** (20% → `0.20`).
- Prices are per share. A display-only contract multiplier (×100) may be added later.

### 4.4 Edge cases (defined behaviour, not crashes)
- `T = 0`: price equals intrinsic value `max(S−K, 0)` / `max(K−S, 0)`; Greeks reported as their limiting values (Delta 0/±1, others 0).
- Very small σ or T: handled by the `T = 0` rule below a small threshold, avoiding division by zero.
- Inputs outside allowed ranges are rejected with HTTP 400 (see §6.3).

### 4.5 Strategy P&L
A strategy is a list of option legs `{option_type: call|put, position: long|short, strike, premium, quantity}` plus a contract `multiplier` (default 100). In the MVP **all legs share one expiry**. (Implemented in `backend/quant/strategies.py`, Phase 2.)
- **Units:** strike and premium are **per share**; quantity is in **contracts**. Every position total (P&L, net premium, max profit/loss, Greeks) is in dollars = per-share amount × sign × qty × multiplier, with `sign = +1` long and `−1` short. Breakevens are spot prices, so they never scale.
- **Entry premium** is stored on each leg and never changed by a scenario. Presets set it to the Black-Scholes price at the entry inputs; a custom premium can be given instead.
- **Net premium** (cash-flow sign): `−Σ sign × qty × mult × premium`; > 0 = credit received, < 0 = debit paid.
- **P&L at expiry** for spot `S_T`: `Σ sign × qty × mult × payoff(S_T) + net premium`.
- **P&L today** (mark-to-model): same, using `bs_price(S, K, T, r, σ)` instead of payoff. Shown as a second curve. The theoretical *value* of the position (ignoring premiums) is available separately.
- **Max profit / max loss and breakevens are exact, not read off a plotting grid.** The expiry P&L is piecewise linear with kinks only at strikes, so it is fully described by its values at `{0, K_1, …, K_n}` and the slope beyond the highest strike (`mult × Σ sign × qty` over calls). Max profit is unlimited if that slope is > 0, and max loss is unlimited if it is < 0; otherwise each is the extreme node value. Breakevens are zeros of each linear piece: node zeros, sign changes between nodes (exact linear interpolation), and a root on the tail. Intervals where the P&L is identically 0 are reported as breakeven ranges.
- **JSON:** unbounded values are `inf` in Python and become `null` with `max_profit_unlimited` / `max_loss_unlimited` flags in `StrategySummary.to_dict()`.
- **Position Greeks:** `Σ sign × qty × mult × leg Greek`.

### 4.6 Monte Carlo (Geometric Brownian Motion)
Exact discretisation (no Euler error), with `Δt = T / n_steps`, `Z ~ N(0,1)`:

$$S_{t+\Delta t} = S_t \exp\!\left[\left(\mu - \tfrac12\sigma^2\right)\Delta t + \sigma\sqrt{\Delta t}\,Z\right]$$

- Default drift `μ = r` (risk-neutral); the user may override μ to see "real-world" scenarios.
- Fully vectorised: one `(n_paths, n_steps)` normal draw, then `cumsum` of log-returns.
- `numpy.random.default_rng(seed)` with an optional seed for reproducible results and tests.
- Output: a small sample of paths for plotting (e.g. 50), percentile bands (5/25/50/75/95), and terminal-price statistics.
- If a strategy is supplied: distribution of expiry P&L, probability of profit (with its binomial standard error √(p(1−p)/n)), expected P&L (with standard error), 95% Value-at-Risk and Expected Shortfall (CVaR).
- Limits for a free-tier server: `n_paths ≤ 10 000`, `n_steps ≤ 365`.

---

## 5. Features: MVP vs optional enhancements

### 5.1 Minimum Viable Product (must ship)
| # | Feature | Notes |
|---|---|---|
| M1 | Black-Scholes call & put pricing | §4.1 |
| M2 | Greeks: Delta, Gamma, Theta, Vega, Rho | §4.2 conventions |
| M3 | Input controls: S, K, σ, T (days), r | Sliders + numeric inputs kept in sync |
| M4 | Single-option P&L chart | Expiry curve + "today" curve, current spot marked |
| M5 | Multi-leg strategy builder | Add/remove legs; one shared expiry |
| M6 | Presets: bull call spread, bear put spread, long straddle, long strangle, iron condor | Strikes defined relative to current S; defined once in `strategies.py` |
| M7 | Strategy summary | Net premium, breakevens, max profit/loss, position Greeks |
| M8 | Monte Carlo GBM paths | Path fan chart + terminal-price histogram |
| M9 | Monte Carlo strategy risk | Probability of profit, expected P&L, VaR/CVaR 95% |
| M10 | Dark terminal-style UI | Responsive enough for a laptop screen |
| M11 | Tests + CI | pytest suite run by GitHub Actions on push/PR |
| M12 | Deployment | One Render web service: Flask serves frontend and API (*revised* from GitHub Pages + Render) |

### 5.2 Optional enhancements (only after the MVP is complete and tested)
| Priority | Enhancement |
|---|---|
| E1 | Scenario heatmap: strategy P&L over a grid of spot shocks × volatility shocks |
| E2 | Greek profile charts: Delta/Gamma/Vega of the position vs spot |
| E3 | Time-decay animation: P&L "today" curve stepping toward expiry |
| E4 | Implied volatility solver (Newton-Raphson with bisection fallback) |
| E5 | Continuous dividend yield `q` (Merton extension) |
| E6 | Monte Carlo pricing vs Black-Scholes convergence chart with confidence intervals |
| E7 | More presets (butterfly, covered call, protective put, collars) |
| E8 | Contract multiplier and per-leg custom premiums |
| E9 | Export results (CSV / PNG) and shareable URL state |
| E10 | Different expiries per leg (calendar/diagonal spreads) |

Rule: an enhancement is started only when every MVP acceptance criterion in §7 passes.

---

## 6. API

Base path `/api`. All requests and responses are JSON. Numbers are decimals (σ = 0.2, not 20).

### 6.1 Endpoints
| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | Liveness check (also wakes the Render free-tier instance) |
| POST | `/api/price` | Price + Greeks for a single option |
| GET | `/api/strategies/presets` | Names, labels and descriptions of the preset strategies |
| POST | `/api/strategy/preset` | Build a preset at the current inputs: legs with strikes and model entry premiums |
| POST | `/api/strategy/payoff` | P&L curves, breakevens, summary, position Greeks |
| POST | `/api/strategy/scenario` | Mark-to-market P&L over a spot × volatility grid (heatmap) |
| POST | `/api/simulate` | Monte Carlo paths, statistics, optional strategy risk |

*As implemented (Phase 3):*
- `/api/price` returns **both** call and put (`{"call": {price, greeks}, "put": {...}, "chart": {...}}`); `chart_option_type` chooses the P&L chart. The request no longer takes `option_type`.
- Legs carry an optional per-share `premium`. If it is missing or `null`, the server fills in the Black-Scholes price at the request's inputs and returns the resolved legs. The frontend stores them, so later scenario changes keep the entry premiums fixed.
- Errors also include `"field"` (for example `"legs[0].strike"`).
- For local development, Flask also serves `frontend/` at `http://127.0.0.1:5050/`. CORS allows only the origins listed in the `ALLOWED_ORIGINS` environment variable (comma-separated; localhost by default).

### 6.2 Example shapes
`POST /api/price`
```json
// request
{"S": 100, "K": 100, "T": 0.25, "r": 0.05, "sigma": 0.2, "option_type": "call"}
// response
{"price": 4.6150, "greeks": {"delta": 0.5695, "gamma": 0.0393, "theta": -0.0287, "vega": 0.1964, "rho": 0.1308}}
```
`POST /api/strategy/payoff`
```json
// request
{"S": 100, "T": 0.25, "r": 0.05, "sigma": 0.2,
 "legs": [{"type": "call", "side": "long",  "strike": 95,  "quantity": 1},
          {"type": "call", "side": "short", "strike": 105, "quantity": 1}]}
// response
{"spot_grid": [...], "pnl_expiry": [...], "pnl_today": [...],
 "net_premium": -5.24, "breakevens": [100.24], "max_profit": 4.76, "max_loss": -5.24,
 "greeks": {"delta": ..., "gamma": ..., "theta": ..., "vega": ..., "rho": ...}}
```
`POST /api/simulate`
```json
// request
{"S": 100, "T": 0.25, "r": 0.05, "sigma": 0.2, "mu": null, "n_paths": 2000, "n_steps": 63, "seed": 42, "legs": [...]}
// response
{"time_grid": [...], "sample_paths": [[...], ...], "percentiles": {"p5": [...], "p50": [...], "p95": [...]},
 "terminal": {"mean": ..., "std": ..., "histogram": {...}},
 "strategy": {"prob_profit": ..., "prob_profit_std_error": ..., "expected_pnl": ...,
              "expected_pnl_std_error": ..., "var": ..., "cvar": ..., "histogram": {...}}}
```
(The `/api/price` and bull-call-spread numbers above were checked against the §4 formulas. The strategy figures are per share, i.e. multiplier 1; with the default multiplier of 100 they are ×100, while breakevens are unchanged. `...` marks values left out here. If this document and the tests disagree, the tests are authoritative.)

### 6.3 Validation and errors
| Field | Allowed range |
|---|---|
| `S`, `K`/`strike` | 0.01 … 1 000 000 |
| `premium` | 0 … 1 000 000, or null (model price) |
| `multiplier` | 1 … 10 000 (default 100) |
| `T` | 0 ≤ T ≤ 5 (years) |
| `sigma` | 0.001 ≤ σ ≤ 5 |
| `r`, `mu` | −0.1 ≤ value ≤ 0.5 |
| `quantity` | integer 1 … 100 |
| `legs` | 1 … 8 legs |
| `n_paths`, `n_steps` | 100 … 10 000, 1 … 365, and `n_paths × n_steps` ≤ 2 000 000 |
| `seed` | integer 0 … 2³²−1, or null (random) |
| request body | ≤ 64 KB |

Errors return `400 {"error": "<human-readable message>"}`. Unexpected failures return `500 {"error": "Internal error"}` without leaking a stack trace.

---

## 7. Acceptance criteria

**Pricing (M1–M2)**
- Hull textbook case `S=42, K=40, r=0.10, σ=0.20, T=0.5` gives call ≈ 4.76 and put ≈ 0.81 (to 2 d.p.).
- Put-call parity `C − P = S − K e^{−rT}` holds to 1e-10 across a grid of random inputs.
- Each analytic Greek matches a central finite-difference estimate to within 1e-4 (after unit scaling).
- `T = 0` returns intrinsic value with no warnings or NaNs.

**Strategies (M5–M7)**
- Every preset's expiry P&L equals the hand-computed value at the strikes and at the far ends of the grid.
- Bull call spread max profit = (K2 − K1) − net debit; max loss = net debit.
- Long straddle has two breakevens at `K ± total premium`.
- Position Greeks equal the signed sum of the individual leg Greeks.

**Monte Carlo (M8–M9)**
- Same seed → identical output; different seeds → different output.
- With μ = r, sample mean of `S_T` lies within 3 standard errors of `S e^{rT}`.
- Discounted mean of the simulated call payoff lies within 3 standard errors of the Black-Scholes price.
- VaR ≤ expected P&L and CVaR ≤ VaR (both expressed as P&L, losses negative).

**API**
- Every endpoint returns 200 with the documented keys for valid input.
- Every out-of-range field in §6.3 returns 400 with a message naming the field.
- Responses contain no NaN/Infinity (invalid JSON).

**Frontend**
- Changing any slider updates the price, Greeks, and chart without a page reload.
- Selecting a preset populates the legs table and updates all strategy outputs.
- A backend error is shown to the user as a message, never as a silent failure.
- The page loads and works from the deployed Render service (same origin as the API).

**Engineering**
- `pytest` passes locally and in GitHub Actions on every push to `main`.
- `backend/quant` has no Flask import (checked by a test).

---

## 8. Testing strategy

| Level | What | Tool |
|---|---|---|
| Unit — known values | Textbook prices (Hull), intrinsic values at T=0 | pytest, `pytest.approx` |
| Unit — identities | Put-call parity, Greeks vs finite differences, call price monotone in S and σ | pytest, `@pytest.mark.parametrize` |
| Unit — strategies | Preset payoffs at hand-computed points, breakevens, max profit/loss | pytest |
| Statistical | MC mean and option price within 3 standard errors (fixed seed, so tests are deterministic) | pytest + NumPy |
| API | Status codes, response keys, validation errors, no NaN in JSON | Flask `app.test_client()` |
| Architecture | `backend.quant` modules do not import Flask | pytest |
| Frontend | Manual checklist from §7 (documented in `docs/` with screenshots) | Browser |
| CI | All of the above except manual frontend checks, on push and pull request | GitHub Actions |

Approach: write the tests for each `quant` module alongside the module (test-first where the expected value is known from theory), so every formula is verified independently of the AI that helped write it.

---

## 9. Deployment (single Render web service)
*Revised in the final review: the original plan split the frontend (GitHub Pages) from the backend (Render). One service is simpler and needs no CORS in production.*
- **Render web service (free tier):** Flask serves both `/api/*` and the `frontend/` files from the same origin, so the frontend uses relative API URLs.
- **Build:** `pip install -r requirements.txt`.
- **Start:** `gunicorn backend.app:app --bind 0.0.0.0:$PORT --workers 2 --timeout 60 --access-logfile -`.
- **Health check:** `/api/health`. **Python:** 3.13.3 (`.python-version` and `PYTHON_VERSION`).
- **Configuration:** all settings are in `render.yaml`. `ALLOWED_ORIGINS` is only needed if the frontend is ever hosted on another origin.
- **Cold starts:** free instances sleep when idle, so the first page load can take about a minute.

## 10. Implementation phases
1. `quant/black_scholes.py` + tests (M1, M2)
2. `quant/strategies.py` + tests (M5–M7 logic)
3. `quant/monte_carlo.py` + tests (M8–M9 logic)
4. `validation.py` + `app.py` endpoints + API tests
5. GitHub Actions CI
6. Frontend: layout & theme → pricing panel → strategy builder → Monte Carlo panel
7. Deployment (single Render web service), README, screenshots
8. Optional enhancements from §5.2, in priority order
