# OptionLab

OptionLab is an interactive options pricing and risk analysis platform. I wanted to build something related to my interests in  finance and derivatives trading while applying the skills I learned throughout this course.

Live website: https://optionlab-rwte.onrender.com

## How to use

The application has four main tabs:

- Options Pricer: Adjust the stock price, strike price, volatility, expiration, and interest rate to calculate option prices and Greeks.
- Strategy Builder: Create custom options strategies or choose from existing presets to analyze profit, loss, and breakeven points.
- Monte Carlo Risk: Simulate future stock prices and calculate probability of profit, expected P&L, VaR, and CVaR.
- Model Notes: Learn about the mathematical assumptions and limitations behind the calculations.

## Features I am most proud of

I am particularly proud of the strategy builder and Monte Carlo simulator. The strategy builder calculates exact breakeven points and maximum profit/loss rather than estimating them from a chart. The Monte Carlo simulator also includes a standard error for probability of profit, which helps users understand the uncertainty associated with their simulations.

## Running locally

Clone the repository and run the following commands:

```bash
git clone https://github.com/YashGupta0823/OptionLab.git
cd OptionLab
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m backend.app
```

Open http://127.0.0.1:5050 in your browser.


This project does not require any API keys, passwords, or other secrets. All financial calculations are performed using the Python backend.

## Testing

The project has 257 passing automated tests covering option pricing, strategy calculations, Monte Carlo simulations, and API functionality. GitHub Actions automatically runs the test suite on every push.

## AI usage

I used ChatGPT to help plan its architecture, and I used Claude Code extensively to implement the application, write tests, debug issues, and deploy it.

I directed the development through multiple stages, reviewed the interface, and made decisions regarding the project's features and scope.

AI tools used:
- ChatGPT
- Claude Code