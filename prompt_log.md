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
