# ARCHITECTURE — AI ALGO TRADING PRO

## 1. High-Level System Architecture

```mermaid
flowchart TB
    subgraph UI["Frontend (React + TypeScript + Tailwind + Lightweight Charts)"]
        DASH["19-Screen Dark Dashboard"]
        WS_CLIENT["WebSocket Live Client"]
    end

    subgraph API["Backend API Layer (FastAPI + Pydantic v2)"]
        REST["Modular REST Routers"]
        WS_SRV["WebSocket Hub"]
        AUTH["Auth / RBAC / Request Validation"]
    end

    subgraph CORE["Domain Engines (Phases 3–11)"]
        MD["Market Data Engine\n(Freshness, Dedup, Rate Limit)"]
        STRAT["Strategy Engine\n(20 Independent Modules)"]
        DEC["Decision & Option\nSelection Engine"]
        RISK["Risk Management Engine\n(Charges, Sizing, Kill Switch)"]
        EXEC["Execution Engine\n(Backtest / Paper / Locked Live)"]
        ML["ML Research Pipeline\n(Offline Only)"]
        TG["Telegram Notifier"]
    end

    subgraph ADAPTERS["External Interfaces"]
        SIM["Simulated Data Provider\n(Labeled SIMULATED)"]
        CSV["Historical CSV Replay"]
        BROKERS["Authorized Broker Adapters\n(Groww / Angel One / Upstox)"]
    end

    subgraph STORAGE["Persistence"]
        DB[("SQLite (WAL) / PostgreSQL\nSQLAlchemy 2.0 ORM")]
        AUDIT["Audit & System Logs"]
    end

    DASH <-->|HTTP JSON| REST
    WS_CLIENT <-->|WS| WS_SRV
    REST --> AUTH
    REST --> DB
    REST --> RISK
    REST --> MD
    WS_SRV --> MD

    MD --> SIM
    MD --> CSV
    MD -.->|Disabled until configured| BROKERS
    MD --> STRAT
    STRAT --> DEC
    DEC --> RISK
    RISK --> EXEC
    EXEC --> DB
    EXEC -.->|Locked by default| BROKERS
    EXEC --> TG
    ML --> DB
    RISK --> AUDIT
    EXEC --> AUDIT
```

## 2. Safety & Data Integrity Boundaries

1. **Data Provenance Tagging:** Every tick, candle, option snapshot, signal, order, trade, and performance metric carries `data_source` (`SIMULATED`, `CSV_REPLAY`, `GROWW`, `ANGEL_ONE`, `UPSTOX`) and `verification_status` (`SIMULATED`, `VERIFIED`, `UNVERIFIED`).
2. **Hard Live-Trading Lock:** `settings.live_trading_enabled` defaults to `False`. The `/api/v1/system/mode` endpoint enforces explicit server-side safety gates (env flag + authenticated confirmation + verified live data + passing compliance checklist + kill switch inactive) and rejects unauthorized transitions with HTTP `403`.
3. **Secret Isolation:** Broker API keys, secrets, TOTP keys, and Telegram bot tokens live exclusively in server-side environment variables / secret storage. Frontend endpoints return only boolean configuration flags and masked fingerprints (e.g., `****abcd`).
4. **PostgreSQL Portability:** ORM models avoid SQLite-specific types, use explicit column lengths and `Numeric`/`Float`/`DateTime(timezone=True)` types, and isolate engine pragmas strictly to SQLite URLs.

## 3. Database Entity-Relationship Diagram (19 Tables)

```mermaid
erDiagram
    users ||--o{ audit_logs : performs
    instruments ||--o{ candles : has
    instruments ||--o{ option_chain_snapshots : has
    instruments ||--o{ market_ticks : has
    instruments ||--o{ signals : targets
    instruments ||--o{ orders : trades
    instruments ||--o{ positions : holds
    instruments ||--o{ trades : records
    strategies ||--o{ strategy_runs : executes
    strategies ||--o{ signals : emits
    signals ||--o{ orders : triggers
    orders ||--o{ trades : fills
    trades ||--o{ capital_ledger : updates
    backtest_runs ||--o{ strategy_runs : groups

    users {
        int id PK
        string username UK
        string email UK
        string password_hash
        string role
        bool is_active
        datetime created_at
    }
    instruments {
        int id PK
        string symbol UK
        string exchange
        string segment
        string instrument_type
        int lot_size
        float tick_size
        bool is_active
    }
    market_ticks {
        int id PK
        int instrument_id FK
        float ltp
        float bid
        float ask
        int volume
        int open_interest
        string data_source
        datetime exchange_ts
        datetime received_ts
    }
    candles {
        int id PK
        int instrument_id FK
        string timeframe
        datetime open_ts
        float open
        float high
        float low
        float close
        int volume
        string data_source
    }
    option_chain_snapshots {
        int id PK
        int instrument_id FK
        string expiry_date
        float strike
        string option_type
        float ltp
        float bid
        float ask
        int volume
        int open_interest
        int change_in_oi
        float iv
        float delta
        float gamma
        float theta
        float vega
        string data_source
        datetime snapshot_ts
    }
    strategies {
        int id PK
        string code UK
        string name
        string category
        bool is_enabled
        bool is_implemented
        string status
        string parameters_json
        datetime updated_at
    }
    strategy_runs {
        int id PK
        int strategy_id FK
        int backtest_run_id FK
        string mode
        string status
        string verification_status
        datetime started_at
        datetime finished_at
        string metrics_json
    }
    signals {
        int id PK
        int instrument_id FK
        int strategy_id FK
        string action
        string option_symbol
        float strike
        string option_type
        string expiry_date
        float signal_score
        string market_regime
        string timeframe
        string justification
        string risk_factors
        string rejection_reason
        string data_source
        string verification_status
        datetime created_at
    }
    orders {
        int id PK
        string idempotency_key UK
        int instrument_id FK
        int signal_id FK
        string mode
        string trading_symbol
        string side
        string order_type
        int quantity
        int lot_size
        float price
        float stop_loss
        float target_price
        string status
        string broker_order_id
        string data_source
        datetime created_at
        datetime updated_at
    }
    positions {
        int id PK
        int instrument_id FK
        string mode
        string trading_symbol
        string option_type
        float strike
        string expiry_date
        int quantity
        float avg_entry_price
        float current_price
        float stop_loss
        float trailing_stop
        float target_price
        float deployed_capital
        float unrealized_pnl
        string status
        datetime opened_at
        datetime closed_at
    }
    trades {
        int id PK
        int instrument_id FK
        int order_id FK
        string mode
        string strategy_code
        string trading_symbol
        string option_type
        float strike
        string expiry_date
        int quantity
        float entry_price
        float exit_price
        float gross_pnl
        float total_charges
        float net_pnl
        string exit_reason
        string verification_status
        datetime entry_ts
        datetime exit_ts
    }
    capital_ledger {
        int id PK
        string entry_type
        float amount
        float balance_after
        string mode
        string reference_id
        string description
        string verification_status
        datetime created_at
    }
    risk_events {
        int id PK
        string event_type
        string severity
        string message
        string details_json
        bool resolved
        datetime created_at
    }
    backtest_runs {
        int id PK
        string name
        string mode
        string instrument_symbol
        string status
        string verification_status
        datetime start_date
        datetime end_date
        string config_json
        string summary_json
        datetime created_at
    }
    broker_configs {
        int id PK
        string broker_code UK
        string display_name
        bool is_enabled
        bool supports_live
        bool has_api_key
        bool has_api_secret
        string connection_status
        string compliance_notes
        datetime last_verified_at
    }
    notifications {
        int id PK
        string channel
        string event_type
        string severity
        string title
        string message
        string status
        datetime created_at
    }
    system_settings {
        int id PK
        string key UK
        string value_json
        string category
        string description
        datetime updated_at
    }
    audit_logs {
        int id PK
        int user_id FK
        string actor
        string action
        string resource
        string status
        string details_json
        datetime created_at
    }
    system_logs {
        int id PK
        string level
        string module
        string message
        string metadata_json
        datetime created_at
    }
```

## 4. Operating Mode State Machine

```mermaid
stateDiagram-v2
    [*] --> PAPER: Default boot
    PAPER --> BACKTEST: User runs historical replay
    BACKTEST --> PAPER: Replay complete
    PAPER --> HALTED: Kill switch / daily loss breach / stale data
    HALTED --> PAPER: Manual reset + checks pass
    PAPER --> LIVE_LOCKED: Live requested without gates
    LIVE_LOCKED --> PAPER: Gate denied (403)
    note right of LIVE_LOCKED
        LIVE mode requires env flag,
        verified live data feed,
        compliance sign-off, and
        explicit human activation.
    end note
```
