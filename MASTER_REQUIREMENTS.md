# MASTER REQUIREMENTS — AI ALGO TRADING PRO

**Version:** 2.0  
**Last Updated:** 2026-12-18  
**Priority Scale:** `P0` (Safety/Capital Critical), `P1` (Core Platform), `P2` (Research/Enhancement)

| Req ID | Priority | Domain | Requirement | Acceptance Criteria | Status | Automated Tests |
| --- | --- | --- | --- | --- | --- | --- |
| `REQ-MD-001` | P0 | Market Data | Broker-independent provider protocol supporting Simulated, CSV Replay, Groww, Angel One SmartAPI, Upstox | Data source & `is_live_data` tagged on every tick/candle/chain row | **IMPLEMENTED** | `TC-MD-001`, `TC-API-005` |
| `REQ-DQ-001` | P0 | Data Quality | Validate freshness, OHLC integrity, negative/zero price, crossed spread, duplicates, out-of-order ts, gaps | Invalid/stale/duplicate records rejected with reason code; real signals blocked on SIMULATED/STALE data | **IMPLEMENTED** | `TC-DQ-001`..`TC-DQ-006` |
| `REQ-MR-001` | P1 | Market Replay | Deterministic historical CSV/bar replay without look-ahead bias | Sequential chronological emission; bar `t+1` never visible at `t` | **IMPLEMENTED** | `TC-MR-001` |
| `REQ-OA-001` | P1 | Options Analytics | Black-Scholes pricing, Delta/Gamma/Theta/Vega Greeks, PCR (OI & Volume), Max Pain, OI wall detection | Greeks match analytical bounds (`0<Delta_CE<1`, `Gamma>0`, `Vega>0`, `Theta<0`) | **IMPLEMENTED** | `TC-OA-001`..`TC-OA-003` |
| `REQ-TA-001` | P1 | Technical Analysis | Pure NumPy/Pandas indicators: EMA, SMA, RSI, ATR, VWAP, Bollinger Bands, Supertrend, MACD | Zero look-ahead (uses `<= t` data only); handles warmup NaNs safely | **IMPLEMENTED** | `TC-TA-001`..`TC-TA-003` |
| `REQ-RG-001` | P1 | Market Regime | Classify `BULLISH`, `BEARISH`, `SIDEWAYS`, `HIGH_VOLATILITY`, `LOW_VOLATILITY`, `UNCERTAIN` | Returns deterministic regime, rationale, and eligible strategy tags | **IMPLEMENTED** | `TC-RG-001` |
| `REQ-SV-001` | P0 | Signal Validation | Reject weak, conflicting, stale, simulated (for live), illiquid, wide-spread, or over-budget setups | Returns explicit `NO TRADE` with structured `rejection_reasons[]` | **IMPLEMENTED** | `TC-SV-001`, `TC-SV-002` |
| `REQ-RM-001` | P0 | Risk Management | INR 25,000 capital, max risk INR 250/trade, max daily loss INR 500, max 2 trades/day, min 1:2 net R:R, max 1 open pos | Pre-trade gate rejects any violation; never compromises limits | **IMPLEMENTED** | `TC-RM-001`..`TC-RM-006` |
| `REQ-TC-001` | P0 | Transaction Costs | Include brokerage, STT (sell), exchange fees (NSE/BSE), SEBI fee, stamp duty (buy), GST 18%, spread & slippage | Round-trip charge & breakeven points computed deterministically | **IMPLEMENTED** | `TC-TC-001`, `TC-TC-002` |
| `REQ-PS-001` | P0 | Position Sizing | Dynamic lot-aligned sizing; never narrow valid SL; `NO TRADE` if 1 lot > risk budget | Output qty always multiple of `lot_size` or `0` (`NO TRADE`) | **IMPLEMENTED** | `TC-PS-001`, `TC-PS-002` |
| `REQ-OM-001` | P0 | OMS / Execution | Strict order state machine, idempotency keys, partial fill handling, no blind retry on `UNKNOWN`, restart recovery | Illegal transitions raise errors; duplicate keys return existing order; `UNKNOWN` freezes retries | **IMPLEMENTED** | `TC-OM-001`..`TC-OM-005` |
| `REQ-PT-001` | P1 | Paper Trading | Automated paper entry, mark-to-market, break-even/trailing SL, target, time-based EOD exit, ledger posting | Full lifecycle persists Order → Position → Trade → CapitalLedger accurately | **IMPLEMENTED** | `TC-PT-001`..`TC-PT-004` |
| `REQ-EB-001` | P1 | Event Bus | In-process pub/sub event bus connecting data, quality, regime, risk, OMS, health, and notifications | Decoupled handlers; subscriber failures isolated and counted | **IMPLEMENTED** | `TC-EB-001` |
| `REQ-HM-001` | P1 | Health & Ops | System health monitoring, DB latency, schema migrations, automated backup script, CI workflow | `/api/v1/system/health-detail` returns live subsystem statuses & release gate progress | **IMPLEMENTED** | `TC-HM-001` |
| `REQ-BT-001` | P1 | Backtesting | Event-driven historical backtester with conservative intrabar SL/target ordering | Marks ambiguous candles conservatively; outputs `SIMULATED` | **PARTIAL** (Foundation ready; full multi-month replay UI Phase 8) | `TC-BT-001` |
| `REQ-RS-001` | P2 | Quant Research | Parameter optimization, walk-forward, Monte Carlo, sensitivity, overfitting/leakage checks, champion vs challenger | Never auto-deploys optimized models to live | **PLANNED (Phase 8–9)** | `TC-RS-001` |
| `REQ-ML-001` | P2 | Machine Learning | Chronological Logistic Regression / Random Forest / Gradient Boosting vs rule-based baselines | Zero leakage split; offline only | **PLANNED (Phase 9)** | `TC-ML-001` |
| `REQ-TG-001` | P1 | Notifications | Telegram delivery with instrument, strike, expiry, qty, entry, SL, target, capital, charges, net R:R | Masked token; mocked delivery tests pass | **PARTIAL** (DB/API/masked config ready; live HTTP sender Phase 10) | `TC-TG-001` |
| `REQ-UI-001` | P1 | Dashboard | Responsive dark terminal: indicators overlay, OI chart, Greeks, paper simulator, risk/health, 10 release gates | `tsc --noEmit && vite build` succeeds; zero fabricated metrics | **IMPLEMENTED** | `TC-UI-001` |
| `REQ-LV-001` | P0 | Live Gate | 10 mandatory release gates enforced; `LIVE` disabled by default (`HTTP 403`) | Cannot bypass via UI, REST, or generic settings | **IMPLEMENTED** | `TC-LV-001`, `TC-API-003` |
