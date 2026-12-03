# OptionLab — Final Code Review

**Date:** 2026-12-02
**Reviewer:** Claude Code (AI). This is not a human review.
**Scope:** `backend/`, `frontend/`, tests, CI and deployment configuration, at commit `501f202`. Each finding is marked fixed or accepted. Fixes are in the commit that adds this file.

## Verification performed
- **Unit and API tests:** 254 passed, also run with warnings treated as errors.
- **Production-like browser run:** gunicorn started with the Render start command on a port other than the development port, then 50 checks driven in Chrome with Playwright. 50/50 passed, with no console errors or Content Security Policy violations.
- **Local modes:** Flask on :5050, and a static server on :8000 calling the API on :5050, both loaded and priced correctly.
- **Dependencies:** the pinned NumPy 2.5.5 and SciPy 1.18.1 have manylinux wheels for CPython 3.13, so a Render build does not compile them.

## High priority

| # | Finding | Status |
|---|---|---|
| H1 | **The frontend would not work in production.** `api.js` chose the API URL `http://127.0.0.1:5050` on any origin that was not port 5050 or `github.io`. On Render the page would have called the visitor's own machine. Reproduced by serving the app with gunicorn on port 8080: "Backend unreachable", and every API request went to `127.0.0.1:5050`. | **Fixed.** The default is now same-origin (relative URLs). Only the local static dev server (`localhost:8000`) uses the local backend URL. A regression test was added, and the fix was verified in the browser on the production-like origin. |

## Medium priority

| # | Finding | Status |
|---|---|---|
| M1 | **Low contrast for small secondary text.** `--faint` (#566070) was 2.9:1 on the panels, below WCAG AA's 4.5:1 for small text. | **Fixed.** `--faint` is now #76819a (4.7:1) and `--muted` is #8a94a6 (6.0:1), keeping the same hierarchy and design. |
| M2 | **No browser security headers, and no integrity check on the CDN script.** | **Fixed.** Responses now include a Content-Security-Policy (scripts only from this origin and `cdn.plot.ly`, `frame-ancestors 'none'`), `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY` and `Referrer-Policy`. The Plotly `<script>` has a SHA-384 `integrity` hash with `crossorigin`. Tested. |
| M3 | **CI needed updating.** It used `actions/checkout@v4` and `setup-python@v5` (Node 20 runtimes, which GitHub is retiring), had no explicit token permissions, and its Python version was not tied to the deployment's. | **Fixed.** Now uses `checkout@v5` and `setup-python@v6`, `permissions: contents: read`, a 10-minute timeout, the Python version from `.python-version`, and an extra `node --check` syntax step for the frontend JS. |
| M4 | **No deployment configuration.** There was no start command for `$PORT`, no pinned Python version for Render, and the docs still described GitHub Pages hosting. | **Fixed.** Added `render.yaml` (build, start, health check, `PYTHON_VERSION`) and `.python-version`. Updated SPEC §9 and the README. |

## Low priority (accepted, documented)

| # | Finding | Rationale |
|---|---|---|
| L1 | Any `ValueError` becomes HTTP 400, so an unexpected internal `ValueError` (a bug) would look like a client error. | The engines use `ValueError` for invalid input. It is now also logged as a warning so bugs stay visible in the Render logs. |
| L2 | No per-client rate limiting. | Each request is bounded: simulation size cap (≤ 2M path points, 0.07 s worst case), 64 KB body limit, 2 workers, 60 s timeout. Acceptable for a free-tier demo. |
| L3 | Input ranges are duplicated in `main.js` (`FIELDS`) and `validation.py`. | The server is authoritative and rejects anything the client misses. The client copy only gives faster feedback. |
| L4 | Tables are rendered with `innerHTML`. | Every interpolated value is a number or a server-validated enum (`call`/`put`, `long`/`short`). Error messages use `textContent`. No user-supplied string reaches `innerHTML`. |
| L5 | Plotly is loaded from a CDN. | Avoids a build step and vendored files. If the CDN is unavailable the charts fail but the numbers still render. |
| L6 | The Render free tier sleeps when idle. | The first visit after idling takes about a minute. Documented in the README. |
| L7 | Monte Carlo P&L is not discounted, and the heatmap varies only spot and volatility at the current days to expiry. | Stated in the UI and in the Model Notes. |
| L8 | The browser tests are not in CI. | The Playwright scripts were run locally and are not part of the repository. CI covers the 254 Python tests and JS syntax. |

## Mathematical correctness: checked, no new issues
- **Black-Scholes:** prices match Hull's textbook examples, put-call parity holds to 1e-10, and every Greek matches finite differences to 1e-4. The expiry and zero-volatility limits are exact and documented.
- **Strategies:** max profit/loss and breakevens are exact (piecewise-linear payoff plus tail slope). Random strategies are cross-checked against dense grids. Long/short sign, premium accounting and multiplier scaling are each covered by tests that fail when the code is deliberately broken.
- **Monte Carlo:** exact GBM steps. The mean, the discounted call payoff and the probability of profit each fall within 3 standard errors of theory. CVaR ≤ VaR ≤ mean. (A floating-point case where CVaR exceeded VaR was found and fixed in Phase 3.)
- **Conventions:** probability of profit counts P&L > 0 strictly. VaR/CVaR are P&L values, so losses are negative. The risk-neutral or custom drift used is labelled with every result.

## Addendum: after deployment
| # | Finding | Status |
|---|---|---|
| M5 | **The first GitHub Actions run failed:** `The version '3.13.3' with architecture 'x64' was not found for Ubuntu 26.04.` `ubuntu-latest` had moved to 26.04, and the workflow requested the exact patch version from `.python-version`, a change made in this review (M3). | **Fixed in `9aced9e`:** `runs-on: ubuntu-24.04`, `python-version: "3.13"`. The CI run on `9aced9e` succeeded. Render's configuration is unchanged. |

**Deployment check:** at <https://optionlab-rwte.onrender.com>, `/api/health` returns 200 and the 50-check browser suite passes with no console errors.

## Post-review change
- **Probability-of-profit standard error** (`ce57224`): `risk_metrics` now returns `prob_profit_std_error = √(p(1−p)/n)`. It is exposed by `/api/simulate` and shown in the Monte Carlo view. Tests check a known value, zero when every outcome agrees, agreement with the observed spread across 200 seeds, and 1/√n scaling. Test count after this change: 257. Re-verified locally in Chrome (51/51 checks).

## Further improvement, not implemented
Antithetic variates in `simulate_gbm_paths` (`backend/quant/monte_carlo.py`), a variance-reduction technique that pairs each draw Z with −Z. Not implemented. It would need an even `n_paths` and a standard error computed from pair averages, because the paired paths are not independent.
