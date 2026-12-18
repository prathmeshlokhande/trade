# PROJECT PLAN — AI ALGO TRADING PRO

## 1. Objective & Principles

Build a production-structured, modular, intraday index options buying platform for NIFTY 50, BANK NIFTY, and SENSEX prioritizing:
1. Capital protection and deterministic risk gates over trade frequency.
2. Honest separation of `SIMULATED`, `VERIFIED`, and `UNVERIFIED` data/results.
3. No look-ahead bias, no martingale, no averaging losers, no overnight carry.
4. `LIVE` execution locked off by default pending explicit approval and compliance verification.

## 2. Folder Structure

```text
AI_ALGO_TRADING_PRO/
├── backend/
│   ├── app/
│   │   ├── __init__.py
│   │   ├── main.py                  # FastAPI app, middleware, lifespan, routers
│   │   ├── core/
│   │   │   ├── config.py            # Pydantic settings (.env, secret masking)
│   │   │   ├── security.py          # Password hashing, JWT tokens, RBAC helpers
│   │   │   ├── logging_setup.py     # Structured logging + DB log sink
│   │   │   └── constants.py         # Modes, data statuses, Indian market hours
│   │   ├── db/
│   │   │   ├── session.py           # SQLAlchemy 2.0 engine (SQLite WAL / PostgreSQL)
│   │   │   ├── models.py            # Normalized ORM schema (19 tables)
│   │   │   └── seed.py              # Initial instruments, strategies, ledger, settings
│   │   ├── schemas/                 # Pydantic v2 request/response contracts
│   │   │   └── api.py
│   │   ├── services/
│   │   │   ├── market_data.py       # Simulated/replay label-enforced provider interface
│   │   │   ├── risk_service.py      # Risk configuration & pre-trade guard primitives
│   │   │   └── audit_service.py     # Immutable audit & system log helpers
│   │   └── api/
│   │       ├── routes/              # Modular REST routers
│   │       │   ├── system.py        # Health, status, mode, settings, logs, kill switch
│   │       │   ├── market.py        # Instruments, market watch, candles, option chain
│   │       │   ├── trading.py       # Signals, positions, orders, trades, live gate
│   │       │   ├── strategies.py    # 20 strategies registry & toggle config
│   │       │   ├── analytics.py     # Capital ledger, performance summary, backtests
│   │       │   └── integrations.py  # Broker configs (masked), notifications, auth
│   │       └── ws.py                # WebSocket live state & simulated tick stream
│   ├── tests/
│   │   ├── conftest.py              # Isolated test DB & FastAPI TestClient
│   │   ├── test_database.py         # Schema, constraints, WAL/ORM tests
│   │   ├── test_api.py              # Core endpoints, validation, live-lock safety
│   │   ├── test_risk_and_ledger.py  # Risk rules, budget gate, ledger invariants
│   │   └── test_websocket.py        # WebSocket handshake & SIMULATED payload tagging
│   └── __init__.py
├── frontend/
│   ├── index.html
│   ├── package.json
│   ├── tsconfig.json
│   ├── vite.config.ts
│   ├── tailwind.config.js
│   ├── postcss.config.js
│   └── src/
│       ├── main.tsx
│       ├── index.css
│       ├── types/api.ts             # TypeScript API contracts
│       ├── lib/api.ts               # Typed HTTP + WebSocket client
│       ├── components/
│       │   ├── Layout.tsx           # Dark sidebar + top mode/safety header
│       │   ├── ui.tsx               # Cards, badges, tables, empty states
│       │   └── CandlestickChart.tsx # TradingView Lightweight Charts wrapper
│       ├── pages/                   # All 19 dashboard screens
│       └── App.tsx
├── scripts/
│   ├── setup_windows.ps1            # Create .venv, install deps, scaffold .env
│   └── start_windows.ps1            # Start FastAPI + Vite dev servers
├── docker-compose.yml
├── Dockerfile.backend
├── Dockerfile.frontend
├── .env.example
├── .gitignore
├── requirements.txt
└── *.md (Documentation suite)
```

## 3. 14-Phase Implementation Roadmap

| Phase | Scope | Deliverables | Exit / Acceptance Criteria |
| --- | --- | --- | --- |
| **1** | Requirements, architecture & setup | Docs suite, folder structure, `.venv`, `requirements.txt`, `.env.example`, Docker, Windows scripts | All docs created; environment reproducible on Windows; zero hardcoded secrets |
| **2** | Database & professional dashboard | SQLAlchemy 19-table schema, FastAPI REST+WS API, 19-screen React TS dark dashboard, initial tests | DB initializes cleanly; all 19 screens load without errors; `PAPER TRADING` & `SIMULATED` badges prominent; live trading locked; backend pytest + frontend build pass |
| **3** | Market data adapters & replay engine | Broker-independent provider protocol, CSV replay, Groww/Angel One/Upstox adapter stubs, freshness/dedup/rate-limit validators | Rejects stale/incomplete ticks; zero duplicate candles; timestamps normalized to IST |
| **4** | Indicators & 20 strategy modules | NumPy/Pandas indicators + 20 isolated configurable strategies | Each strategy unit-tested on deterministic fixtures; no look-ahead bias |
| **5** | Signal & option selection engine | Multi-timeframe regime classifier, explainable scoring, Black-Scholes Greeks, liquidity/spread/lot-size filter | Returns `BUY CALL`/`BUY PUT`/`HOLD`/`EXIT`/`NO TRADE` with reasons; rejects illiquid or unaffordable contracts |
| **6** | Risk management engine | Full charge calculator (STT, GST, brokerage, stamp, exchange, slippage), dynamic sizing, ATR/technical/trailing/BE SL, daily/DD/kill-switch guards | Never narrows SL to fit budget; returns `NO TRADE` if 1 lot > INR 250 risk; all edge tests pass |
| **7** | Automatic paper trading | Event-driven simulated fill engine, active position monitor, time-based EOD square-off, restart recovery | Full entry→trail→exit lifecycle persisted to DB ledger with accurate charges |
| **8** | Backtesting & validation | Event-driven historical engine, conservative intrabar SL/target ordering, walk-forward & Monte Carlo | Zero look-ahead bias verified; outputs `SIMULATED` / `AMBIGUOUS` flags accurately |
| **9** | Machine learning research | Chronological Logistic Regression, Random Forest, Gradient Boosting pipelines; baseline comparisons | Strict train/val/test chronological split; no auto-deploy to live |
| **10** | Telegram notifications | Async notifier with retries, rate limiting, full trade breakdown formatting | Mocked tests verify payload fields (instrument, strike, expiry, qty, SL, target, charges, R:R) |
| **11** | Broker execution (sandbox/mocked) | Order state machine, idempotency keys, partial fill/reject handling, reconciliation | Zero blind retries on unknown status; tested against mocked broker responses |
| **12** | Automated testing, security & deploy | Expanded Pytest + Playwright E2E, Allure/HTML reports, security audit, Docker verification | All safety/UI/API/restart tests green; secret scan clean |
| **13** | Forward paper trading validation | Extended live-market paper run (with verified data feed) tracking slippage & drift | Documented multi-week paper stats with zero safety breaches |
| **14** | Optional live activation | Compliance checklist, static IP/API verification, explicit human approval | Disabled unless all gates pass and user manually unlocks |

## 4. Phase 1 & 2 Checklist

- [x] Inspect workspace and installed runtimes (`Python 3.12.6`, `Node v22.17.1`, `npm 10.9.2`)
- [x] Create full documentation suite (`README.md`, `PROJECT_PLAN.md`, `ARCHITECTURE.md`, `REQUIREMENTS.md`, `RISK_POLICY.md`, `STRATEGY_DOCUMENTATION.md`, `TEST_PLAN.md`, `API_DOCUMENTATION.md`, `DEVELOPMENT_STATUS.md`)
- [x] Create `.env.example`, `.gitignore`, `requirements.txt`, Dockerfiles, `docker-compose.yml`, Windows scripts
- [ ] Implement FastAPI backend with SQLAlchemy 19-table schema (SQLite WAL + PostgreSQL ready)
- [ ] Implement WebSocket endpoint and clearly labeled `SIMULATED` data provider
- [ ] Build 19-screen React + TypeScript + Tailwind dark dashboard with Lightweight Charts
- [ ] Implement backend Pytest suite (with HTML report) and run frontend typecheck + production build
- [ ] Verify end-to-end startup and update `DEVELOPMENT_STATUS.md`

## 5. Acceptance Criteria (Phase 1 & 2)

1. Application boots cleanly on Windows using `.venv` without global `pip install`.
2. SQLite database auto-initializes all 19 normalized tables with foreign keys and seed data.
3. Database configuration supports switching `DATABASE_URL` to `postgresql+psycopg://...` without model rewrites.
4. Dashboard displays all 19 requested screens and all 12 KPI cards in a responsive dark-mode UI.
5. `PAPER TRADING` mode banner and `SIMULATED DATA` badges are unmistakably visible.
6. No fabricated win rate, Sharpe ratio, profit factor, or historical equity returns are shown.
7. `LIVE TRADING` cannot be activated via UI or API while safety gates are locked (`403` response).
8. Risk Management screen persists validated parameters to DB and exposes functional Emergency Kill Switch with audit log entry.
9. Broker Configuration screen never returns raw API keys/secrets.
10. Automated Pytest tests pass and `npm run build` succeeds with zero TypeScript errors.
