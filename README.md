# OptionLab

Interactive European options pricing and quantitative risk analytics: Black-Scholes pricing, Greeks, multi-leg strategy P&L and Monte Carlo risk, in a dark financial-terminal interface.

- **Live application:** <https://optionlab-rwte.onrender.com> (Render free tier: the first visit after a period of inactivity can take about a minute)
- **Repository:** <https://github.com/YashGupta0823/OptionLab>
- **Health check:** <https://optionlab-rwte.onrender.com/api/health>

![Strategy Builder: iron condor with exact breakevens, position Greeks and a spot × volatility heatmap](docs/screenshots/strategy.png)

## Features

| View | What it does |
|---|---|
| **Options Pricer** | Call and put prices and all five Greeks (Delta, Gamma, Theta per day, Vega and Rho per 1 percentage point). Interactive spot, strike, days to expiry, volatility and rate inputs. P&L chart at expiry and today. |
| **Strategy Builder** | Seven presets (long call, long put, bull call spread, bear put spread, long straddle, long strangle, iron condor). Add, remove and edit legs. Fixed entry premiums. Contract multiplier. Exact max profit/loss (including unlimited) and breakevens. Position Greeks. Expiry and mark-to-model P&L charts. Spot × volatility scenario heatmap. |
| **Monte Carlo Risk** | Geometric Brownian motion paths with a chosen number of paths and steps and an optional seed. Risk-neutral or custom drift, clearly labelled. Probability of profit and expected P&L, each with its standard error. 95% VaR and CVaR, P&L histogram. |
| **Model Notes** | Assumptions, units, edge cases and limitations of the models. |

## Architecture

```
Browser (HTML/CSS/vanilla JS + Plotly)  ──JSON──▶  Flask (backend/app.py)  ──▶  backend/quant/*  (NumPy/SciPy)
   api.js · charts.js · main.js                      routes, validation,          black_scholes.py
                                                     errors, headers              strategies.py
                                                                                  monte_carlo.py
                                                                                  validation.py
```

- **All maths lives in `backend/quant`**, as plain functions with no Flask imports (enforced by tests). They take scalars or NumPy arrays, so one call evaluates a whole chart grid.
- **`backend/app.py`** only parses, validates, calls the quant code and returns JSON. It also serves `frontend/`, so the deployed app is a single origin.
- **The frontend does no financial calculations.** It keeps the input state, debounces requests, discards stale responses, and draws charts.
- **The design is stateless:** every request carries all its inputs, with no database or sessions.

Details: [SPEC.md](SPEC.md) (design, maths, API, acceptance criteria).

| Path | Role |
|---|---|
| `backend/quant/black_scholes.py` | Prices and Greeks (vectorised, documented expiry and zero-volatility limits) |
| `backend/quant/strategies.py` | Legs, P&L, exact max profit/loss and breakevens, presets |
| `backend/quant/monte_carlo.py` | GBM paths, probability of profit, VaR/CVaR |
| `backend/quant/validation.py` | Request validation and resource limits |
| `backend/app.py` | Flask routes, error handling, security headers |
| `frontend/` | `index.html`, `css/styles.css`, `js/api.js` (requests), `js/charts.js` (plots), `js/main.js` (state and UI) |
| `tests/` | 257 pytest tests: unit, statistical and API |

## Run locally

```bash
git clone https://github.com/YashGupta0823/OptionLab.git
cd OptionLab
python3 -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt

python -m backend.app                # then open http://127.0.0.1:5050
pytest                               # run the test suite
```

Requires Python 3.13. The charts load Plotly.js from a CDN, so the browser needs internet access.

Optional: to serve the frontend from a separate static server, keep the backend running and in a second terminal run `cd frontend && python3 -m http.server 8000`, then open <http://127.0.0.1:8000>.

## Testing and CI

- **257 pytest tests:**
  - textbook Black-Scholes values, put-call parity, and Greeks vs finite differences;
  - exact strategy analytics, including tests that fail if long/short is reversed or premiums are double-counted;
  - Monte Carlo results within 3 standard errors of theory, and the probability-of-profit standard error checked against the spread across 200 seeds;
  - API validation, errors, CORS and security headers.
- **GitHub Actions** (`.github/workflows/tests.yml`, Ubuntu 24.04, Python 3.13) runs pytest and a JavaScript syntax check on every push and pull request.
- **Browser workflows** were checked with Playwright scripts run locally and against the live site. They are not in CI.

## Security

- **Input validation:** every API field is checked against explicit ranges (`backend/quant/validation.py`). Errors return HTTP 400 naming the field. Unexpected errors return a generic 500 without a stack trace.
- **Resource limits:**
  - Monte Carlo: n_paths ≤ 10,000, n_steps ≤ 365, and n_paths × n_steps ≤ 2,000,000;
  - at most 8 legs;
  - request bodies at most 64 KB;
  - gunicorn timeout 60 s.
- **Browser protection:**
  - Content-Security-Policy (scripts only from this origin and the pinned Plotly CDN file);
  - Subresource Integrity hash on the Plotly script;
  - `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: same-origin`.
- **No secrets:** there are no API keys, accounts, cookies or databases. JSON responses never contain NaN or Infinity.
- **CORS:** off in production (same origin). An allow-list from `ALLOWED_ORIGINS` is used only for local development.
- **Known limitation:** no per-client rate limiting. See [REVIEW.md](REVIEW.md).

## Deployment

One Render web service, configured in `render.yaml`:

| Setting | Value |
|---|---|
| Build command | `pip install -r requirements.txt` |
| Start command | `gunicorn backend.app:app --bind 0.0.0.0:$PORT --workers 2 --timeout 60 --access-logfile -` |
| Health check | `/api/health` |
| Python | `PYTHON_VERSION=3.13.3` (also `.python-version`) |

| Variable | Default | Purpose |
|---|---|---|
| `PORT` | `5050` locally (Render sets it in production) | Port to listen on |
| `ALLOWED_ORIGINS` | localhost:5050 and :8000 | CORS allow-list. Not needed in production. |

## Model assumptions and limitations

- **Models:** Black-Scholes for European options with no dividends, constant volatility and rate, and T = days ÷ 365. Monte Carlo uses GBM, which has no jumps or fat tails.
- **Monte Carlo probabilities are model outputs:** risk-neutral by default, or conditional on a drift you choose. They are not forecasts.
- **Strategies:** all legs share one expiry. There are no stock legs, American options or volatility smile.
- **Purpose:** education and analysis only. This is not trading advice.

## Documentation

- [SPEC.md](SPEC.md): architecture, maths, API, acceptance criteria, testing strategy
- [REVIEW.md](REVIEW.md): final code review findings and fixes
- [prompt_log.md](prompt_log.md): every prompt given to the AI, what it did, and my decisions

---

## Screenshots

| Options Pricer | Monte Carlo Risk |
|---|---|
| ![Options Pricer](docs/screenshots/pricer.png) | ![Monte Carlo Risk](docs/screenshots/montecarlo.png) |

The Strategy Builder is shown at the top of this README.

## AI usage

The course permits full AI assistance. OptionLab was built with **Claude Code** (Anthropic, model Claude Opus 5.5) in the VS Code extension. Every prompt is recorded verbatim in [prompt_log.md](prompt_log.md), with what the AI did and the decisions I made.

- **Claude Code** wrote the code, tests and documentation (including this README, SPEC.md and REVIEW.md). It also ran the tests and the browser checks, found and fixed bugs, and made the commits.
- **My decisions and actions, as recorded in my prompts:**
  - the project idea, feature set and technology stack, and the constraints (no paid APIs or keys, a phased test-driven build);
  - the requirements for each phase, for example explicit entry premiums, a contract multiplier, exact (not grid-based) max profit/loss and breakevens, tests that catch reversed positions and double-counted premiums, and clearly labelled Monte Carlo drift;
  - approving the architecture and sign conventions, and reviewing the interface myself;
  - choosing a single Render service, creating the GitHub repository, deploying to Render, and reporting the CI failure together with the fix direction;
  - adding the `prob_profit_std_error` field to `RiskMetrics`.

## Reflection

See [REFLECTION.md](REFLECTION.md).
