# SYSTEM ARCHITECTURE (v2.0 — Event-Driven Platform)

## 1. Modular Engine Architecture

```mermaid
flowchart TB
    subgraph DATA["Data & Replay Layer"]
        PROV["Data Providers\n(Simulated / CSV Replay / Authorized Brokers)"]
        DQ["Data Quality Engine\n(Freshness, Dedup, OHLC, Spread, Gaps)"]
        REPLAY["Market Replay Engine\n(Chronological, No Look-Ahead)"]
    end

    BUS(("In-Process Event Bus\n(Isolated Pub/Sub + Metrics)"))

    subgraph INTEL["Quantitative Intelligence Layer"]
        TA["Technical Analysis Engine\n(EMA, SMA, RSI, ATR, VWAP, BB, Supertrend, MACD)"]
        OA["Options Analytics Engine\n(Black-Scholes Greeks, PCR, Max Pain, OI Walls)"]
        REGIME["Market Regime Engine\n(6-State Classifier)"]
        SIG["Signal Validation Engine\n(Rejects weak/stale/conflicting/illiquid)"]
    end

    subgraph RISK["Capital Protection Layer"]
        COST["Transaction Cost Engine\n(Brokerage, STT, GST, Stamp, Exch, SEBI, Slippage)"]
        SIZE["Position Sizing Engine\n(Lot-Aligned, Never Shrinks SL)"]
        RM["Risk Management Engine\n(Daily Loss, Max Trades, 1:2 R:R, Kill Switch)"]
    end

    subgraph EXEC["Execution & Lifecycle Layer"]
        OMS["Order Management System (OMS)\n(FSM, Idempotency, Partial Fill, No Blind Retry)"]
        EMS["Execution Management System (EMS)\n(Paper Fill / Locked Live Broker Port)"]
        PAPER["Paper Trading Engine\n(Auto Entry, BE/Trail SL, Target, EOD Exit)"]
    end

    subgraph OPS["Observability & Persistence"]
        DB[("SQLite WAL / PostgreSQL\nVersioned Schema + Backups")]
        HEALTH["System Health Monitor\n(Engine Stats, DB Latency, 10 Release Gates)"]
        UI["19-Screen Dark Trading Terminal\n(React + TS + Tailwind + Lightweight Charts)"]
    end

    PROV --> DQ
    REPLAY --> DQ
    DQ -->|TICK / CANDLE / CHAIN| BUS
    BUS --> TA
    BUS --> OA
    TA --> REGIME
    OA --> REGIME
    REGIME --> SIG
    SIG --> RM
    COST --> SIZE
    SIZE --> RM
    RM -->|ORDER_REQUEST| OMS
    OMS --> EMS
    EMS --> PAPER
    PAPER --> DB
    OMS --> DB
    HEALTH --> DB
    BUS --> HEALTH
    DB --> UI
    HEALTH --> UI
```

## 2. Backend Engine Directory (`backend/app/engines/`)

| Module | Responsibility |
| --- | --- |
| `event_bus.py` | Lightweight typed pub/sub event bus with subscriber error isolation and throughput metrics |
| `data_quality.py` | Tick/candle/option quote validator (staleness, dedup, out-of-order, OHLC sanity, crossed spread, missing gaps) |
| `market_replay.py` | Chronological bar replay engine preventing look-ahead bias |
| `technical_analysis.py` | Pure NumPy/Pandas indicator library (EMA, SMA, RSI, ATR, VWAP, Bollinger Bands, Supertrend, MACD) |
| `options_analytics.py` | Black-Scholes option pricer, Delta/Gamma/Theta/Vega, PCR (OI/Volume), Max Pain, OI wall summary |
| `market_regime.py` | 6-regime market classifier (`BULLISH`, `BEARISH`, `SIDEWAYS`, `HIGH_VOLATILITY`, `LOW_VOLATILITY`, `UNCERTAIN`) |
| `charges.py` | Deterministic NSE/BSE index options buying round-trip cost, GST, STT, stamp duty, spread & slippage model |
| `position_sizing.py` | Risk-budgeted lot-aligned sizing; guarantees SL is never narrowed to fit budget |
| `signal_validation.py` | Explainable pre-trade filter rejecting stale, simulated (live mode), weak, conflicting, illiquid, or over-budget setups |
| `oms.py` | Strict Order State Machine, idempotency protection, partial fill accounting, unknown-status freeze, restart recovery |
| `paper_trading.py` | Automated paper trading lifecycle (entry, mark-to-market, BE/trailing SL, target, EOD close, DB ledger posting) |
| `health_monitor.py` | Aggregates DB connectivity/latency, event bus counters, kill switch, data source, and 10 release gates |

## 3. Database Migrations & Backup Strategy

- **Migrations:** `backend/app/db/migrations.py` tracks applied versions in `schema_migrations` (`001_initial_19_tables`, `002_system_metadata_and_indexes`).
- **Backups:** `scripts/backup_db.ps1` performs safe timestamped backups of `data/ai_algo_trading.db` into `backups/`.
- **CI/CD Readiness:** `.github/workflows/ci.yml` executes backend Pytest + frontend `tsc` & `vite build` + secret/env sanity checks on every push.
