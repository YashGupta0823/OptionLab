# OptionLab — Reflection

> **Status: draft for the author to complete.**
> Part A is a factual record compiled by Claude Code from the Git history and `prompt_log.md`. Part B holds my personal reflection. Claude Code has not written any personal experiences, opinions or learning outcomes; every *Author* prompt below is for me to answer in my own words.

## Part A — Factual record of the process (compiled from the repository)

| Step | What happened | Evidence |
|---|---|---|
| Initialization | Environment check, project structure, SPEC.md with MVP and enhancements separated | Prompt 1, `06dd705` |
| Black-Scholes engine | Tests written first (red phase confirmed). 85 tests. 9 deliberate bugs injected to check the tests catch them. | Prompt 2, `ab2f8d1` |
| Strategy engine | Exact max profit/loss and breakevens from the piecewise-linear payoff. 114 tests. 12 deliberate bugs injected, all caught. | Prompt 3, `f6f2b6a` |
| Monte Carlo | A test found CVaR > VaR by one floating-point unit for capped losses. Fixed in the engine. | Prompt 4, `8348a6e` |
| Flask API | Tests found a GET on a POST-only route returning 404 instead of 405 (static route shadowing). Fixed. | Prompt 4, `32cd6ea` |
| Frontend | Browser checks found overlapping chart labels, a label hiding part of the P&L line, and a wasted simulation request. All fixed. | Prompt 4, `869a2db` |
| Final review | Found that the deployed page would have called `127.0.0.1:5050` instead of its own server. Fixed before deployment. Security headers and contrast fixes added. | Prompt 5, `2250ecb`, REVIEW.md |
| Deployment | Deployed on Render as one service. The first CI run failed on Ubuntu 26.04 / Python 3.13.3; fixed by pinning `ubuntu-24.04` and Python 3.13. | Prompt 6, `9aced9e` |
| Final improvement | Standard error for probability of profit: I added the field, and Claude Code completed the implementation, UI and tests. 257 tests. | Prompt 8, `ce57224` |

## Part B — Personal reflection (Author)

*Answer in your own words. Delete the guidance in italics.*

### What I set out to build and why
*Author: why this project, and what I wanted to learn.*

### How I worked with the AI
*Author: how you wrote prompts, what you checked yourself, when you accepted or redirected the AI's output (see the decisions recorded in prompt_log.md).*

### What worked well
*Author.*

### Challenges and how they were resolved
*Author: for example, the deployment API-URL bug, the CI runner failure, or anything you found difficult to understand.*

### What I learned (quantitative finance and software engineering)
*Author.*

### Limitations and what I would do next
*Author: the model limitations are listed in the README. Which would you tackle first (for example antithetic variates, dividends, implied volatility) and why?*
