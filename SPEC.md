# OptionLab - Project Specification

## Project Overview

OptionLab is an interactive web application for options pricing, strategy analysis, and quantitative risk management. The goal is to make derivatives analysis accessible through an interactive interface where users can explore different market conditions and trading strategies.

## Core Features

- Black-Scholes pricing for European call and put options.
- Calculation of Delta, Gamma, Theta, Vega, and Rho.
- Custom multi-leg options strategies and seven strategy presets.
- Interactive P&L charts, breakevens, and maximum profit/loss calculations.
- Monte Carlo simulations with probability of profit, expected P&L, VaR, and CVaR.
- Probability-of-profit standard error.
- Spot price and volatility scenario heatmap.
- Responsive financial dashboard.

## Technology Stack

- Backend: Python, Flask, NumPy, SciPy
- Frontend: HTML, CSS, JavaScript
- Visualization: Plotly.js
- Testing: Pytest
- CI: GitHub Actions
- Deployment: Render

## Architecture

The frontend collects user inputs and sends requests to the Flask backend. The backend validates the inputs, performs the financial calculations, and returns JSON responses. The frontend displays the results through interactive charts and tables.

The quantitative calculations are separated into three main modules:

- black_scholes.py: Option pricing and Greeks.
- strategies.py: Multi-leg strategy analysis and P&L calculations.
- monte_carlo.py: Price simulations and risk metrics.

This separation makes the application easier to maintain, understand, and test.

## Design Decisions

- Keep all financial calculations on the backend.
- Use a shared expiration date for multi-leg strategies.
- Preserve entry premiums when changing market scenarios.
- Calculate breakevens and maximum profit/loss analytically rather than estimating them from charts.
- Deploy the frontend and backend together on Render to simplify communication.
- Avoid external APIs and API keys.

## Assumptions and Limitations

The Black-Scholes model assumes European exercise, constant volatility and interest rates, and no dividends. Monte Carlo simulations use geometric Brownian motion. Results are theoretical estimates rather than predictions of actual market performance.

## Testing Strategy

Test pricing calculations against known mathematical results, verify strategy payoffs and breakevens, check Monte Carlo reproducibility, and validate API responses. Browser testing should verify user interactions, error handling, and deployed functionality.

GitHub Actions automatically runs the test suite on every push.

## Acceptance Criteria

- All major features work through the user interface.
- Financial calculations produce accurate results under the stated assumptions.
- Invalid inputs are handled gracefully.
- Automated tests and CI pass.
- The application is publicly accessible.
- No secrets are committed to GitHub.

## Final Status

The application is implemented and deployed, with 257 passing automated tests and 51 successful live browser checks.

Live application: https://optionlab-rwte.onrender.com