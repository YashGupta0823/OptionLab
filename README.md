# OptionLab

Interactive European options pricing and quantitative risk analytics: Black-Scholes pricing, Greeks, multi-leg strategy P&L, and Monte Carlo simulation, with a dark financial-terminal interface.

> **Status:** project initialized. The application has not been built yet. See [SPEC.md](SPEC.md) for the design.

## Local setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
pytest
```

## Documentation
- [SPEC.md](SPEC.md): architecture, maths, API, acceptance criteria, testing strategy
- [prompt_log.md](prompt_log.md): record of AI prompts and human decisions
