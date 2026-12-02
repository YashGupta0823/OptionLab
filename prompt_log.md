# Prompt Log

**Development tool:** Claude Code (Anthropic's agentic coding assistant), model Claude Opus 5.5, used through the VS Code extension.
**Purpose of this log:** to record each prompt I give the AI, what it produced, and what I reviewed, changed, or decided myself, so that AI-generated work and my own contributions are clearly separated.

---

## Prompt 1 — Project initialization (2026-12-02)

### Prompt (verbatim)

```
I am building a new project called OptionLab for my final university Effective Coding with AI project. I am starting from a completely empty directory.

OptionLab will be a professional, interactive options pricing and quantitative risk analytics web application.

The intended features are:

- Black-Scholes European call and put pricing.
- Options Greeks: Delta, Gamma, Theta, Vega, and Rho.
- Interactive underlying price, strike price, volatility, expiration, and risk-free rate controls.
- Interactive profit/loss charts.
- Multi-leg options strategy construction.
- Preset strategies including bull call spreads, bear put spreads, straddles, strangles, and iron condors.
- Monte Carlo simulations of underlying asset price paths.
- Risk visualizations and scenario analysis.
- A professional, dark-themed financial terminal interface.

The intended technology stack is:

- Python and Flask for the backend.
- NumPy and SciPy for quantitative calculations.
- HTML, CSS, and vanilla JavaScript for the frontend.
- Plotly.js for interactive visualizations.
- Pytest for testing.
- GitHub Actions for continuous integration.
- GitHub Pages for frontend deployment and Render for backend deployment.

I want to avoid paid APIs, API keys, and unnecessary dependencies.

My university assignment emphasizes thoughtful design, iterative development, technical understanding, meaningful human contributions, testing, documentation, and regular Git commits.

For this first step only:

1. Inspect my local environment and check whether Python, Git, and the necessary development tools are installed.
2. Initialize a local Git repository.
3. Create a clean, modular project directory structure.
4. Create an appropriate .gitignore.
5. Create a Python virtual environment and install the initial dependencies.
6. Create a requirements.txt file.
7. Create a SPEC.md describing the proposed architecture, data flow, features, API endpoints, mathematical assumptions, acceptance criteria, and testing strategy.
8. Separate the minimum viable product from optional enhancements so that the core application remains manageable.
9. Create an initial prompt_log.md identifying Claude Code as the development tool and recording this initial prompt verbatim.
10. Make an initial Git commit for the project setup if Git is configured.

Do not build the actual application yet. Do not create a remote GitHub repository or deploy anything yet.

Keep the architecture simple enough that an undergraduate statistics and computational finance student can understand and explain every major component in a technical interview.

At the end, report:
- Environment checks.
- Files and directories created.
- Dependencies installed.
- Architecture decisions and their rationale.
- Git status.
- Any issues that require my attention.
- Recommended next implementation step.

Stop after completing this initialization phase so I can review the architecture before proceeding.
```

### What Claude Code did
- Checked the environment: Python 3.13.3, pip 25.2, venv, Git 2.50.1 (user name/email configured), Node 24. The GitHub CLI (`gh`) is not installed.
- Created `~/OptionLab`, ran `git init -b main`, and created a `.venv` virtual environment.
- Installed Flask 3.1.3, NumPy 2.5.5, SciPy 1.18.1, gunicorn 27.0.1, and pytest 9.2.0, and pinned them in `requirements.txt` (runtime) and `requirements-dev.txt` (adds pytest).
- Created the modular layout (`backend/quant`, `frontend`, `tests`, `docs`, `.github/workflows`). Each stub file holds only a docstring that describes its responsibility. No logic yet.
- Wrote `SPEC.md` (architecture, data flow, maths, API, MVP vs enhancements, acceptance criteria, testing strategy). It checked the spec's example numbers against the Black-Scholes formulas and corrected one bull-call-spread example that was wrong.
- Made the initial commit.

### My review / decisions
- _To be completed by me after reviewing SPEC.md: which architecture decisions I accept, change, or reject, and why._

---

## Prompt 2 — Phase 1: Black-Scholes pricing engine (2026-12-02)

### Prompt (verbatim)

```
Proceed with Phase 1 of OptionLab.

I approve the following architecture decisions:
- All quantitative calculations remain on the Python backend, with debouncing on the frontend later to prevent excessive requests.
- All legs of a multi-leg strategy will share one expiration date for the MVP.
- Keep the current modular, stateless architecture.

Implement the Black-Scholes pricing engine in backend/quant/black_scholes.py.

Requirements:

1. Implement European call and put option pricing using the standard Black-Scholes formula.
2. Calculate Delta, Gamma, Theta, Vega, and Rho.
3. Express Theta per calendar day and Vega and Rho per one percentage point.
4. Support both scalar inputs and NumPy arrays where appropriate so that we can efficiently generate payoff and scenario charts later.
5. Handle zero time to expiration, invalid inputs, and numerical edge cases gracefully. Explicitly document how Greeks are handled when they are undefined.
6. Use clear variable names, type hints, and concise docstrings explaining the mathematical formulas.
7. Keep all quantitative logic independent of Flask.

Follow a test-driven development approach. Write meaningful tests before implementing the functions, including:

- Known textbook Black-Scholes call and put prices.
- Put-call parity.
- Analytical Greeks compared against finite-difference approximations.
- Zero-time-to-expiration behavior.
- Invalid input handling.
- Consistency between scalar and vectorized calculations.

Run the tests and fix any failures. Do not weaken the tests simply to make them pass.

Create a GitHub Actions workflow that runs pytest on every push and pull request. Use a Python version compatible with the project's pinned dependencies.

Do not build the frontend, strategy engine, Monte Carlo engine, or Flask API yet.

Append my actual prompt verbatim to prompt_log.md. Record the implementation decisions, test results, and any bugs discovered during this phase. Do not invent human-written contributions.

Once everything passes, make a Git commit with a meaningful message.

At the end, provide:
- Files created or modified.
- A simple explanation of how the pricing engine works.
- The functions and their responsibilities.
- Example pricing and Greek outputs.
- Test results.
- Any mathematical assumptions or limitations.
- Git commit hash and status.
- Recommended next step.

Stop after completing this phase so I can review the implementation.
```

### Decisions stated in my prompt
These architecture decisions from the Prompt 1 review are written in the prompt above, in my own words:
- All quantitative calculations stay on the Python backend; the frontend will debounce requests later.
- All legs of a multi-leg strategy share one expiration date in the MVP.
- Keep the modular, stateless architecture.

### What Claude Code did
**Test-first workflow**
1. Wrote `tests/test_black_scholes.py` before any implementation and ran it against the empty stub. Collection failed with `ImportError` (the red phase).
2. Implemented `backend/quant/black_scholes.py`, then re-ran the tests: **83 passed** on the first run.
3. Every test passed on the first try, which could mean the tests are too weak. To check, Claude Code inserted 9 deliberate bugs into the implementation one at a time and confirmed that each made at least one test fail. The bugs were: theta per trading day (÷252), vega/rho not scaled by 100, wrong sign of σ²/2 in d1, wrong sign in call theta, no theta = 0 at expiry, at-the-money expiry delta 0 instead of 0.5, rho missing the discount factor, no check for negative T, and division by zero when σ√T = 0. The original file was restored afterwards.
4. Added a test that `d1_d2` raises when σ√T = 0. Final suite: **85 passed, 0 failed**, also with `-W error` (no warnings allowed).

**Implementation decisions**
- Public functions: `d1_d2`, `bs_price`, `call_price`, `put_price`, `bs_greeks` (which returns a `Greeks` NamedTuple). The validation and core-formula helpers are private.
- Inputs may be scalars, lists or NumPy arrays and are broadcast together. All-scalar inputs return Python `float`s; otherwise the result is an array.
- Units: theta ÷ 365 (per calendar day); vega and rho ÷ 100 (per percentage point).
- **Degenerate regime** (σ√T < 1e-12, i.e. T = 0 or σ = 0): uses the exact zero-volatility limit, the discounted intrinsic value `max(S − Ke^{−rT}, 0)`, which equals the payoff at T = 0. Greek conventions:
  - Delta is 1/0 (call) or −1/0 (put). At the money it is ±0.5, the limit of N(d1).
  - Gamma and vega are 0. At the money gamma is an undefined infinite spike; it is reported as 0 so the results stay finite and JSON-safe.
  - Theta is 0 at T = 0 (the option has expired). For σ = 0 with T > 0 it is the strike's discounting carry.
  - Rho follows the limit and is 0 at T = 0.
  - These conventions are documented in the module docstring.
- Invalid inputs raise `ValueError` with a message naming the field:
  - S ≤ 0, K ≤ 0, T < 0 or σ < 0
  - NaN, inf, None or non-numeric values
  - an `option_type` other than `'call'` or `'put'`
  - shapes that cannot be broadcast together

  A single bad element in an array rejects the whole call; the function never silently returns NaN.
- Negative interest rates are allowed. The narrower API range limits (SPEC §6.3) belong to `validation.py` in a later phase.
- Prices from the formula are clipped at 0 to remove floating-point cancellation noise deep out of the money.
- Added a test that importing `black_scholes` does not import Flask (SPEC §7, engineering criterion).
- Added `.github/workflows/tests.yml`. It runs pytest on Python 3.13 (the local interpreter, compatible with the pinned NumPy 2.5.5 / SciPy 1.18.1) on every push and pull request, and replaces the placeholder `.gitkeep`.

**Cross-checks**
- Hull Example 15.6: call 4.7594, put 0.8086; d1 = 0.7693, d2 = 0.6278.
- Hull Greeks example (S=49, K=50, T=20/52, r=5%, σ=20%): Δ 0.5216, Γ 0.0655, Θ −0.0118/day, vega 0.1211, ρ 0.0891.
- The SPEC §6.2 `/api/price` example (4.6150 and its Greeks) and the bull-call-spread net premium (5.24) are reproduced exactly.

**Bugs discovered**
- No bugs were found in the implementation: no test ever failed except in the intended red phase.
- One tooling slip, not a code bug: `git rm .github/workflows/.gitkeep` also removed the empty directory, so the first attempt to write the workflow file failed. It was re-created.

**Not built (as instructed):** frontend, strategy engine, Monte Carlo engine, Flask API.

### My review / decisions
- _To be completed by me after reviewing the implementation and tests._

---

## Prompt 3 — Phase 2: Multi-leg strategy engine (2026-12-02)

### Prompt (verbatim)

```
Proceed with Phase 2 of OptionLab: the multi-leg options strategy engine.

The Black-Scholes engine is complete, and all 85 existing tests pass. Preserve the existing architecture and functionality.

Read SPEC.md and backend/quant/black_scholes.py before implementing anything.

Implement backend/quant/strategies.py with the following functionality:

1. Define a clean representation for an individual option leg, including option type (call or put), position (long or short), strike price, quantity, and entry premium.

2. Support constructing strategies with multiple option legs sharing one expiration date.

3. Calculate:
- Individual and combined profit/loss at expiration.
- Theoretical mark-to-market profit/loss before expiration using the existing Black-Scholes engine.
- Net premium paid or received.
- Maximum possible profit and loss.
- All breakeven prices, including cases with no breakeven or a range of breakevens.
- Aggregate portfolio Delta, Gamma, Theta, Vega, and Rho.

4. Implement configurable strategy presets:
- Long call
- Long put
- Bull call spread
- Bear put spread
- Long straddle
- Long strangle
- Iron condor

5. Support vectorized calculations over a range of underlying prices so we can generate interactive P&L charts later.

6. Clearly distinguish theoretical option value from actual profit/loss based on entry premiums. Do not silently change entry premiums when evaluating a scenario.

7. Correctly distinguish per-share values from per-contract values using an explicit contract multiplier.

8. Handle unlimited maximum profit or loss correctly. Do not estimate maximum profit/loss or breakevens solely from a finite plotting grid. Determine them from the piecewise-linear expiration payoff and its tail behavior. Ensure unbounded results can later be represented safely in JSON.

9. Validate inputs and handle unusual or invalid strategy configurations gracefully.

10. Keep the code readable, modular, and sufficiently simple for me to explain during a technical interview.

Use test-driven development. Write tests covering known analytical results for the strategy presets, breakeven calculations, bounded and unbounded profit/loss, aggregation of Greeks, position signs, contract multipliers, vectorized calculations, and invalid inputs.

Include tests that would catch accidentally reversing a long and short position or incorrectly double-counting entry premiums.

Run the entire test suite, including all existing Black-Scholes tests. Fix any failures and do not weaken existing tests.

Do not implement Monte Carlo simulations, Flask endpoints, or frontend functionality yet.

Append this prompt verbatim to prompt_log.md, along with the actual implementation decisions, test results, and any issues encountered. Leave human review and contribution sections for me to complete personally.

Make a meaningful Git commit after all tests pass.

At the end, provide:
- Files created or modified.
- Main functions and their responsibilities.
- Example outputs for a bull call spread, long straddle, and iron condor.
- How maximum profit/loss and breakevens are calculated.
- Test results.
- Important design decisions and limitations.
- Git commit hash and status.
- Recommended next step.

Stop after this phase so I can review the strategy engine.
```

### Requirements stated in my prompt
These Phase 2 requirements come from my prompt above and change the original SPEC:
- Explicit entry premiums on each leg, never changed by scenarios.
- An explicit contract multiplier.
- Exact (not grid-based) max profit/loss and breakevens, with JSON-safe unbounded values.
- Tests that catch reversed long/short positions and double-counted premiums.

### What Claude Code did
**Test-first workflow**
1. Wrote `tests/test_strategies.py` (114 tests) before the implementation. Running it against the missing module failed at collection with `ImportError` (the red phase).
2. Implemented `backend/quant/strategies.py`. The full suite then passed on the first run: **199 passed** (85 existing Black-Scholes tests, unchanged, plus 114 new), also with `-W error`.
3. Every test passed on the first try again, so Claude Code checked that the tests are sensitive by inserting 12 deliberate bugs one at a time. Each one made tests fail:

   | Deliberate bug | Tests failed |
   |---|---|
   | long/short reversed | 26 |
   | premium double-counted at expiry | 19 |
   | premium ignored in mark-to-market | 3 |
   | net-premium sign flipped | 8 |
   | multiplier ignored | 19 |
   | unbounded profit not detected | 5 |
   | tail slope taken from puts instead of calls | 9 |
   | tail breakeven missed | 4 |
   | infinite breakeven range missed | 3 |
   | bear-put strikes swapped | 1 |
   | infinity leaked into the JSON dict | 1 |
   | Greeks ignoring the short sign | 4 |

   The original file was restored afterwards.

**Implementation decisions**
- **Data model:** `OptionLeg` is a frozen (immutable) dataclass: option_type, position, strike, premium, quantity. Strike and premium are per share; quantity is a whole number of contracts. `Strategy` is a frozen dataclass holding a tuple of legs and an explicit `multiplier` (default 100). Immutability is what guarantees that evaluating a scenario cannot change an entry premium.
- **Units:** every position total is in dollars = per-share amount × sign × quantity × multiplier. Breakevens, strikes and premiums are per share. Setting `multiplier=1` gives per-share figures.
- **Sign convention:** `net_premium` uses the cash-flow sign (> 0 credit received, < 0 debit paid). This matches the −5.24 per-share example already in SPEC §6.2. `max_loss` is reported as the lowest P&L, so it is negative.
- **Value vs P&L:**
  - `position_value` is the Black-Scholes value of the legs and ignores premiums.
  - `mark_to_market_pnl` = value + net premium.
  - `expiry_pnl` = signed payoff + net premium.
  - Each P&L function has a `*_by_leg` version that returns shape `(n_legs, …)`.
- **Exact extremes and breakevens:**
  - The P&L at expiry is evaluated at the nodes {0, every strike}. The tail slope beyond the highest strike is computed as multiplier × (integer sum of signed call quantities), so legs that cancel give exactly 0.
  - Breakevens are node zeros, sign changes between nodes (linear interpolation is exact on a straight line), and a root on the tail.
  - Pieces where the P&L is identically zero are returned as `ranges`, which may extend to `inf`.
  - "Zero" means |P&L| ≤ 1e-9 × the largest |node P&L|.
- **JSON safety:** `StrategySummary.to_dict()` converts `inf` to `None` and adds `max_profit_unlimited` / `max_loss_unlimited` flags. Tests check the result with `json.dumps(..., allow_nan=False)`.
- **Presets:**
  - Seven explicit functions (`long_call` … `iron_condor`) take their strikes as arguments and check the strike ordering.
  - `build_preset(name, S, T, r, sigma, width=0.05, quantity, multiplier)` places strikes at S × (1 ± width), and at S × (1 ± 2·width) for the condor wings.
  - Premiums come from `priced_leg`, which uses the existing Black-Scholes engine.
- **Validation:** `ValueError` messages name the bad field (option_type, position, strike, premium, quantity, multiplier, width, spot, preset name, misordered strikes).
- **SPEC.md §4.5** updated to describe the explicit premiums, the multiplier, the cash-flow sign and the exact max/breakeven method. The old text used a grid-edge "unlimited" rule. The §6.2 example now notes that its strategy figures are per share.

**Cross-checks** (S=100, T=0.25, r=5%, σ=20%, width 5%, ×100)
- **Bull call spread 95/105:** net premium −523.65, max profit 476.35, max loss −523.65, breakeven 100.24. This matches the SPEC §6.2 per-share figures ×100.
- **Long straddle:** max loss −798.78, unlimited profit, breakevens 92.01 and 107.99.
- **Iron condor 90/95/105/110:** credit 226.89, max loss −273.11, breakevens 92.73 and 107.27.

**Issues encountered**
- No implementation bugs were found.
- Two of Claude Code's own test drafts were fixed before the first run:
  - A test named "no breakeven when always profitable" actually used a payoff that touches zero at one point. It was split into two correctly named tests.
  - A stray `s and` expression was removed.

**Not built (as instructed):** Monte Carlo, Flask endpoints, frontend.

### My review / decisions
- _To be completed by me after reviewing the strategy engine._
