# API DOCUMENTATION — AI ALGO TRADING PRO

Base URL (local dev): `http://127.0.0.1:8000`
OpenAPI / Swagger UI: `http://127.0.0.1:8000/docs`
WebSocket URL: `ws://127.0.0.1:8000/ws/stream`

## System & Safety (`/api/v1/system`)

- `GET /health` — Service health, DB status, active mode, kill switch, data source flag.
- `GET /overview` — Aggregated payload for all 12 KPI cards, market status, broker status, mode, and data freshness.
- `GET /mode` — Operating mode (`PAPER` default), live lock state, and gate checklist.
- `POST /mode/request` — Attempt mode switch; returns HTTP `403` when attempting `LIVE` without all safety gates satisfied.
- `GET /risk-config` — Current persisted risk configuration (capital, max risk/trade, daily loss, max trades, R:R, kill switch).
- `PUT /risk-config` — Update validated risk parameters (writes audit log; forbids unsafe values).
- `POST /kill-switch/activate` — Activate emergency kill switch, halt trading, log risk event + audit record.
- `POST /kill-switch/reset` — Reset kill switch with explicit reason (logged).
- `GET /settings` / `PUT /settings/{key}` — Persisted platform settings.
- `GET /logs` — Filterable `system_logs` feed.
- `GET /audit-logs` — Immutable `audit_logs` feed.

## Market Data (`/api/v1/market`)

- `GET /instruments` — Registered instruments (`NIFTY`, `BANKNIFTY`, `SENSEX`) with reference lot sizes and exchanges.
- `GET /watch` — Latest watchlist quotes (tagged `data_source: "SIMULATED"`, `is_live_data: false`).
- `GET /candles?symbol=NIFTY&timeframe=5m&limit=100` — OHLCV candles for Lightweight Charts (`SIMULATED` label enforced).
- `GET /option-chain?symbol=NIFTY&expiry=...` — Option chain snapshot with CE/PE OI, volume, IV, Greeks, bid/ask (`SIMULATED` label enforced).

## Trading & Risk (`/api/v1/trading`)

- `GET /signals` — Recorded signals (empty until Phase 4/5 verified engine runs unless simulated test records exist).
- `GET /positions` — Active positions.
- `GET /orders` — Order book.
- `GET /trades` — Closed trade history with `verification_status`.
- `GET /risk-events` — Triggered risk events and circuit breakers.
- `GET /live-readiness` — Detailed live-trading gate checklist (all gates explicitly reported `LOCKED`/`PENDING`).

## Strategies (`/api/v1/strategies`)

- `GET /` — All 20 registered quantitative strategies and status.
- `PATCH /{code}` — Enable/disable toggle (note: unimplemented Phase 4 strategies stay flagged `is_implemented: false`).

## Analytics & Capital (`/api/v1/analytics`)

- `GET /performance` — Performance metrics split cleanly into `VERIFIED`, `SIMULATED`, and `UNVERIFIED` buckets (zero fabricated figures).
- `GET /capital-ledger` — Immutable capital ledger entries and balance summary.
- `POST /capital-ledger/entry` — Record validated virtual deposit or withdrawal in non-LIVE mode.
- `GET /backtests` — Historical backtest runs list.

## Integrations (`/api/v1/integrations`)

- `GET /brokers` — Broker adapter registry (Groww, Angel One SmartAPI, Upstox, CSV, Simulated) — **never** returns raw secrets.
- `PATCH /brokers/{broker_code}` — Toggle adapter enabled flag (does not enable live orders).
- `GET /notifications` — Notification history & Telegram configuration status (masked).

## WebSocket (`/ws/stream`)

Streams JSON envelopes every few seconds containing:
- `type`: `"heartbeat"` | `"market_update"` | `"system_status"`
- `mode`: `"PAPER"` (or `"HALTED"` when kill switch is active)
- `data_source`: `"SIMULATED"`
- `is_live_data`: `false`
- `timestamp_ist`: ISO-8601 IST timestamp
- `payload`: Latest simulated index quotes (strictly labeled simulated)
