# REQUIREMENTS — AI ALGO TRADING PRO

## 1. Functional Requirements

- **FR-01 Markets & Instruments:** Support NIFTY 50, BANK NIFTY (NSE), and SENSEX (BSE) intraday index options (CE/PE buying only), with extensible instrument metadata including actual exchange lot sizes and tick sizes.
- **FR-02 Market Data Abstraction:** Decouple strategy/risk/execution logic from provider implementations (Groww API, Angel One SmartAPI, Upstox API, CSV replay, Simulated). Tag every record with `data_source` and `verification_status`.
- **FR-03 Data Quality Gates:** Enforce freshness, duplicate prevention, missing-data detection, exchange timestamp normalization, and rate limits. Block real signals on stale/incomplete/simulated data.
- **FR-04 Strategy Engine:** Provide 20 independent, toggleable strategy modules testable in isolation prior to ensemble combination.
- **FR-05 Decision & Option Selection:** Evaluate 1m/3m/5m/15m/30m/1h timeframes, classify regime, output `BUY CALL`/`BUY PUT`/`HOLD`/`EXIT`/`NO TRADE`, explain score/risks/rejections, and filter options by Greeks, IV, spread, OI, volume, affordability, and actual lot size.
- **FR-06 Risk Management:** Enforce INR 25,000 initial capital, INR 250 max planned risk/trade, INR 500 max daily loss, max 2 trades/day, min 1:2 net R:R, max 1 open position, options buying only, full statutory/brokerage/slippage cost inclusion, and kill switch.
- **FR-07 Execution Modes:** Support `BACKTEST`, `PAPER` (default), and `LIVE` (hard-locked off by default) with idempotency, reconciliation, and restart recovery.
- **FR-08 Backtesting & ML:** Chronological, look-ahead-free simulation with conservative intrabar SL/target handling, walk-forward validation, Monte Carlo, and offline ML comparison against rule-based baselines.
- **FR-09 Analytics & Capital Ledger:** Track realized/unrealized P&L, charges, withdrawals, drawdowns, Sharpe/Sortino, expectancy, clearly separated into `VERIFIED`, `SIMULATED`, and `UNVERIFIED`.
- **FR-10 Dashboard & Notifications:** Responsive 19-screen dark-mode React dashboard with 12 KPI cards, prominent mode/data banners, and Telegram notification integration.

## 2. Non-Functional Requirements

- **NFR-01 Portability:** Runs locally on Windows (PowerShell + `.venv`) and in Docker; SQLite WAL initially, PostgreSQL via `DATABASE_URL` swap.
- **NFR-02 Security:** Zero secrets in frontend code or Git; server-side env storage; password hashing; JWT auth foundation; immutable audit logs; strict Pydantic request validation.
- **NFR-03 Reliability:** Automatic WebSocket reconnection, idempotent order keys, safe restart state recovery, explicit error handling without silent exception swallowing.
- **NFR-04 Honesty & Observability:** Zero fabricated performance numbers or simulated results presented as verified; structured system logs and HTML/Allure test reporting.

## 3. Compliance & Regulatory Notes

- Intraday algorithmic orders on NSE/BSE must comply with SEBI circulars, exchange rules, and broker API terms (e.g., API licensing, rate limits, static IP rules, algo registration where mandated).
- No scraping, authentication bypass, or circumvention of paid data/API licensing.
- Live execution remains locked until compliance checks and explicit operator sign-off are complete.

## 4. Phase 1–2 Environment Assumptions

- Detected local runtimes: `Python 3.12.6`, `pip 24.2`, `Node.js v22.17.1`, `npm 10.9.2`.
- Not currently installed on PATH: `git`, `docker`, `pnpm`. Dockerfiles and compose configs are provided for later container deployment once Docker Desktop is installed.
- Exchange lot sizes evolve periodically by NSE/BSE circular; seeded values are marked as **configurable reference defaults** to be verified against the connected broker instrument master before live/forward paper trading.
