# DEVELOPMENT ROADMAP — AI ALGO TRADING PRO

| Stage | Milestone | Focus | Current State |
| --- | --- | --- | --- |
| M1 | Phase 1–2 Foundation | Requirements, architecture, 19-table ORM, FastAPI REST+WS, 19-screen dark UI | **COMPLETED** |
| M2 | Upgrade Core Engines | Event bus, Data Quality, Market Replay, Indicators, Options Analytics, Regime, Cost Model, Position Sizing, Signal Validator, OMS FSM, Paper Trading Engine, Health Monitor | **COMPLETED (this turn)** |
| M3 | Live Data Adapters | Groww / Angel One SmartAPI / Upstox authorized data feeds + CSV upload endpoint + instrument master sync | Next |
| M4 | 20 Strategy Modules | Implement and independently backtest each of the 20 strategies before any Ensemble | Planned |
| M5 | Backtesting & Research | Full historical option chain backtester, WFA, Monte Carlo, sensitivity, overfitting/leakage guards, Champion vs Challenger | Planned |
| M6 | ML Research Pipeline | Chronological Logistic Regression, Random Forest, Gradient Boosting vs rule-based baselines (offline only) | Planned |
| M7 | Telegram & Broker Sandbox | Real Telegram HTTP sender (mocked tests) + mocked broker execution adapter & reconciliation | Planned |
| M8 | QA & Security Hardening | Playwright E2E, Allure reports, dependency audit, penetration/config checks, Docker runtime verification | Planned |
| M9 | Forward Paper Validation | Minimum **20 trading days** & **50–100 verified paper trades** with zero safety breaches | Gate Pending |
| M10 | Optional Live Activation | Regulatory/SEBI/NSE/BSE/broker sign-off + explicit user approval | **HARD LOCKED** |
