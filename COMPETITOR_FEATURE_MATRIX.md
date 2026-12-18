# COMPETITOR FEATURE MATRIX & GAP ANALYSIS

> Benchmarks reflect **publicly documented capabilities** only. No proprietary source code, private algorithms, or protected intellectual property are copied.

| Capability Area | TradingView | Sensibull | Streak | AlgoTest | Tradetron | QuantConnect | Quantower | AI ALGO TRADING PRO (Current) | Gap & Planned Action |
| --- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | --- |
| Dark Interactive Candlestick Charts | Strong | Basic | Basic | — | — | Good | Strong | **Strong** (Lightweight Charts + EMA/VWAP/BB overlays) | Add drawing tools & saved chart layouts (Phase 12) |
| Option Chain, Greeks & OI Visuals | Partial | **Strong** | — | Good | — | Good | Partial | **Strong Foundation** (Chain, IV, Δ/Γ/Θ/ν, PCR, Max Pain, OI bars) | Connect authorized live broker chain feed (Phase 3) |
| No-Code / Strategy Builder | Pine Script | Strategy Builder | **Strong** | **Strong** | **Strong** | Code (Py/C#) | Code/Visual | **Modular Registry** (20 strategies; technical/regime primitives) | Complete all 20 strategy implementations (Phase 4) |
| Automated Options Backtesting | Bar-level | Payoff only | Good | **Strong** | Good | **Strong** | Good | **Foundation** (Event bus + replay + conservative rules) | Full multi-year option CSV backtester + reports (Phase 8) |
| Walk-Forward & Monte Carlo | — | — | — | Good | — | **Strong** | — | **Planned** (Governance + schema ready) | Implement optimizer, WFA, Monte Carlo, overfitting guard (Phase 8–9) |
| Capital / Risk Discipline (INR 250/500) | Manual | Payoff view | SL/TP | Basic | Basic | Custom code | Risk panel | **Strong (Hard-coded P0)** (Charges, lot-budget `NO TRADE`, kill switch) | Add broker-side OCO/GTT sync verification (Phase 11) |
| Order Lifecycle / OMS / Idempotency | Via broker | Via broker | Via broker | Via broker | Via broker | **Strong** | **Strong** | **Strong Foundation** (FSM, idempotency, no blind retry, restart recovery) | Wire mocked→authorized broker adapters (Phase 11) |
| Paper Trading & Replay | **Strong** | Virtual | Paper | Paper | Paper | **Strong** | **Strong** | **Implemented Core** (Entry→trail/BE→exit→ledger, EOD square-off) | Run 20-day / 50–100 trade forward paper validation (Phase 13) |
| System Health & Release Gates | Status page | — | — | — | Logs | **Strong** | Diagnostics | **Implemented** (Health monitor, event metrics, 10 mandatory gates) | Add Prometheus/Grafana optional export (Phase 12) |
| Order Flow / DOM Heatmap | Basic | — | — | — | — | Tick-level | **Strong** | **Not Yet** (Requires licensed exchange L2/L3 feed) | Defer until authorized Level-2/3 data license obtained |
| Compliance & Live Lock | User responsibility | Broker auth | Broker auth | Broker auth | Broker auth | User/broker | User/broker | **Strong (10-Gate Hard Lock)** | Complete SEBI/NSE/BSE/broker algo verification (Phase 14) |

## Architectural Weaknesses Identified in Existing Phase 1–2 Audit

1. **Flat Services Layer:** Previously only 3 service files existed (`market_data.py`, `risk_service.py`, `audit_service.py`) without decoupled event-driven engines. → **Fixed in this upgrade** via `backend/app/engines/`.
2. **Missing Cost & Lot-Budget Engine:** Charge calculations (STT, GST, brokerage, stamp duty, NSE/BSE fees, SEBI turnover fee, spread, slippage) were passed in as a raw parameter rather than calculated deterministically. → **Fixed in this upgrade** via `engines/charges.py` & `engines/position_sizing.py`.
3. **No Data Quality Validator:** Synthetic quotes bypassed freshness, duplicate, spread, OHLC, and gap checks. → **Fixed in this upgrade** via `engines/data_quality.py`.
4. **No Functional OMS / Paper Trading Engine:** Database tables existed (`orders`, `positions`, `trades`) with zero executable lifecycle logic. → **Fixed in this upgrade** via `engines/oms.py` & `engines/paper_trading.py`.
5. **No Database Migrations or Backup Tooling:** Schema was auto-created without versioned migration tracking or backup script. → **Fixed in this upgrade** via `db/migrations.py` & `scripts/backup_db.ps1`.
6. **Chart & Option Chain Visualizations:** Candlestick screen lacked indicator overlays and entry/exit marker hooks; Option Chain lacked OI bar chart visualization & full Greek columns. → **Fixed in this upgrade**.
