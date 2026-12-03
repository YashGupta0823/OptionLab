# OptionLab

Interactive European options pricing and quantitative risk analytics: Black-Scholes pricing, Greeks, multi-leg strategy P&L, and Monte Carlo simulation, with a dark financial-terminal interface.

- **Live application:** <https://optionlab-rwte.onrender.com> (Render free tier: the first visit after a period of inactivity can take about a minute)
- **Repository:** <https://github.com/YashGupta0823/OptionLab>

> **Status:** core MVP implemented, reviewed ([REVIEW.md](REVIEW.md)) and deployed as one Render web service. See [SPEC.md](SPEC.md) for the design.

## Run locally

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt

python -m backend.app        # API + frontend on http://127.0.0.1:5050
```

Open <http://127.0.0.1:5050>. Flask serves both the API and the static frontend, so nothing else is needed. The charts load Plotly.js from a CDN, so the browser needs internet access.

Optional: to serve the frontend from a separate static server, keep the backend running and in a second terminal run:

```bash
cd frontend && python3 -m http.server 8000   # then open http://127.0.0.1:8000
```

## Tests

```bash
pytest            # 254 tests: Black-Scholes, strategies, Monte Carlo, API
```

GitHub Actions runs the same suite on every push and pull request (`.github/workflows/tests.yml`, Ubuntu 24.04, Python 3.13).

## Structure

| Path | Role |
|---|---|
| `backend/quant/black_scholes.py` | Prices and Greeks (vectorised, documented edge cases) |
| `backend/quant/strategies.py` | Legs, P&L, exact max profit/loss and breakevens, presets |
| `backend/quant/monte_carlo.py` | GBM paths, VaR/CVaR and probability of profit |
| `backend/quant/validation.py` | Request validation and limits |
| `backend/app.py` | Flask routes only (no formulas) |
| `frontend/` | HTML/CSS/vanilla JS + Plotly. `api.js` (requests), `charts.js` (plots), `main.js` (state and UI) |

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `PORT` | `5050` | Port for `python -m backend.app` (5000 is taken by AirPlay on macOS) |
| `ALLOWED_ORIGINS` | localhost:5050 and :8000 | Comma-separated origins allowed by CORS. Not needed in production, where the page and the API share one origin. |
| `PYTHON_VERSION` | `3.13.3` | Python version on Render (also in `.python-version`) |

## Deployment (Render, single web service)

Deployed at <https://optionlab-rwte.onrender.com> (health check: <https://optionlab-rwte.onrender.com/api/health>). Flask serves both the API and the frontend, so the whole app is one Render web service. `render.yaml` contains the full configuration:
- **Build:** `pip install -r requirements.txt`
- **Start:** `gunicorn backend.app:app --bind 0.0.0.0:$PORT --workers 2 --timeout 60 --access-logfile -`
- **Health check:** `/api/health`

On the free tier the service sleeps when idle, so the first visit can take about a minute.

## Documentation
- [SPEC.md](SPEC.md): architecture, maths, API, acceptance criteria, testing strategy
- [prompt_log.md](prompt_log.md): record of AI prompts and human decisions

Model outputs are for education and analysis. They are not forecasts or trading advice.
