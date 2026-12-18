# AI ALGO TRADING PRO

A modular, risk-first, automated intraday index options trading platform designed for the Indian stock market (NIFTY 50, BANK NIFTY, SENSEX — CE/PE buying only).

> **Safety Notice:** This platform defaults to **PAPER TRADING** with **LIVE TRADING DISABLED**. No real broker orders are placed during development, testing, or paper validation. Until a verified authorized market data provider is configured, all sample market feeds are strictly labeled **`SIMULATED`** and must never be used for real trading signals.

## Current Status

- **Completed:** Phase 1 (Requirements, Architecture, Project Setup) & Phase 2 (Database Schema & Professional Dark-Mode Dashboard)
- **Live Trading:** **DISABLED** (`LIVE_TRADING_ENABLED=false`)
- **Active Data Source:** `SIMULATED` (clearly labeled in API responses and UI)
- See [DEVELOPMENT_STATUS.md](./DEVELOPMENT_STATUS.md) for full milestone tracking.

## Key Features (Phased Roadmap)

- **Supported Instruments:** NIFTY 50, BANK NIFTY (NSE), SENSEX (BSE) — intraday CE/PE buying only; extensible registry for future instruments.
- **Broker-Independent Data Layer:** Interfaces prepared for Groww API, Angel One SmartAPI, Upstox API, CSV Replay, and Simulated feeds.
- **20 Independent Strategy Modules:** Designed for isolated testing before any ensemble weighting (Phase 4).
- **Strict Risk Controls:** INR 25,000 starting capital, INR 250 max planned risk/trade, INR 500 max daily loss, max 2 trades/day, min 1:2 net R:R, max 1 simultaneous position, kill switch, stale-data guard.
- **19-Screen Dark-Mode Dashboard:** React + TypeScript + Vite + Tailwind CSS + Lightweight Charts.
- **Operating Modes:** `BACKTEST`, `PAPER` (default), `LIVE` (locked/disabled).
- **Database:** SQLite locally (WAL mode), PostgreSQL-compatible SQLAlchemy 2.0 ORM models.

## Local Setup (Windows PowerShell)

1. Run the automated setup script:
   ```powershell
   .\scripts\setup_windows.ps1
   ```
   This creates `.venv`, installs Python dependencies from `requirements.txt`, copies `.env.example` to `.env` if missing, and installs frontend npm dependencies.

2. Start backend + frontend:
   ```powershell
   .\scripts\start_windows.ps1
   ```
   - Backend API: `http://127.0.0.1:8000`
   - Interactive OpenAPI Docs: `http://127.0.0.1:8000/docs`
   - Frontend Dashboard: `http://127.0.0.1:5173`

## Running Tests

```powershell
.\.venv\Scripts\pytest --html=reports/pytest_report.html --self-contained-html
```

## Documentation Index

- [PROJECT_PLAN.md](./PROJECT_PLAN.md) — Complete 14-phase plan, checklist, and acceptance criteria
- [ARCHITECTURE.md](./ARCHITECTURE.md) — System architecture, Mermaid diagrams, DB schema, folder structure
- [REQUIREMENTS.md](./REQUIREMENTS.md) — Functional, non-functional, and compliance requirements
- [RISK_POLICY.md](./RISK_POLICY.md) — Capital protection rules, risk budget math, and kill-switch policy
- [STRATEGY_DOCUMENTATION.md](./STRATEGY_DOCUMENTATION.md) — Catalogue of all 20 planned strategy modules
- [TEST_PLAN.md](./TEST_PLAN.md) — QA strategy, test pyramid, and safety test cases
- [API_DOCUMENTATION.md](./API_DOCUMENTATION.md) — REST & WebSocket endpoint reference
- [DEVELOPMENT_STATUS.md](./DEVELOPMENT_STATUS.md) — Current milestone progress, blockers, and assumptions

## Compliance & Disclaimer

Automated trading in Indian markets is subject to SEBI, NSE, BSE, and broker-specific algorithmic trading regulations (including static IP whitelisting, order-rate rules, and exchange approvals where applicable). Verify current broker API documentation and regulatory obligations before attempting any live deployment. This software does **not** guarantee profits or accuracy.
