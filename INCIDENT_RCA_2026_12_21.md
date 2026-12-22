# INCIDENT ROOT CAUSE ANALYSIS — 21 December 2026 (`NO TRADES` Session)

**Investigated:** 2026-12-22 `23:10 IST`  
**Service:** `https://trade-znjn.onrender.com/`  
**Mode:** `PAPER` (`LIVE_TRADING_ENABLED=false`)

## 1. Executive Summary

The Render deployment did **NOT** sleep, crash, restart, or lose Yahoo Finance connectivity during the **21 December 2026** trading session.

**Primary Root Cause (Verified from Live Production DB):**
The automatic scheduler **operated continuously** (`5,644` cycles completed since `2026-12-18T19:30:36 UTC` — virtually 100% uptime, `last_error: ""`) and detected **154 signals** across Dec 21–22, **ALL of which were blocked by the strict `₹250` max risk per trade limit (`RISK_BUDGET_OR_CAPITAL_EXCEEDED`)**:

- Observed across the 100 most recent live `risk_events` on Render:
  - **Dates (UTC):** `2026-12-21` (`7` in latest 100; earlier `54` events `id=1..54` occurred earlier on Dec 21) and `2026-12-22` (`93` events)
  - **Reason:** `100%` **`RISK_BUDGET_OR_CAPITAL_EXCEEDED`**
  - **Deployed Capital (1 min lot, ATM 5-DTE BS proxy):** **`₹9,264.00` to `₹13,749.75`**
  - **Planned Loss at `8%` SL + charges/spread/slippage:** **`min ₹824.04`, `median ₹993.57`, `max ₹1,246.46`**
  - **Configured Risk Budget:** **`₹250.00` max planned loss / trade**
  - **Result:** Minimum 1-lot planned loss is **`3.3× to 5.0×` larger than `₹250.00`**, so the engine correctly refused to narrow stop loss and returned `NO TRADE`.

## 2. Live Evidence Checked

- **Render Uptime & DB Persistence:** `DB_INITIALIZED` preserved at `2026-12-18T19:30:36 UTC`; `cycles_completed: 5644` at `2026-12-22T23:10:41 IST`; `0` crashes, `0` restarts, `0` sleep gaps.
- **Yahoo Finance API Connectivity (Verified HTTP 200):**
  - `^NSEI`: `75` bars (`2026-12-21`), `76` bars (`2026-12-22`)
  - `^NSEBANK`: `75` bars (`2026-12-21`), `76` bars (`2026-12-22`)
  - `^BSESN`: `75` bars (`2026-12-21`), `76` bars (`2026-12-22`)
  - `^INDIAVIX`: `75` bars (`2026-12-21`), `76` bars (`2026-12-22`)
- **IST Timezone Check:** Live rejections occurred during **`14:19–14:21 IST`** (`08:49–08:51 UTC`) on Dec 21 and **`14:36–14:47 IST`** (`09:06–09:17 UTC`) on Dec 22 — timezone math is verified accurate.

## 3. Secondary Observability & Reliability Defects Fixed

1. **`system_logs` Blind Spot:** Rejected signals were written only to `risk_events`, leaving `system_logs` with only the 1 bootstrap row. → **Fixed:** Deduplicated `WARN` rejection logs now persist in `system_logs` per `(symbol, strategy, 5m bar)`.
2. **Missing Rejection Strategy Name:** `DEMO_ENTRY_REJECTED` lacked `strategy_code` in details. → **Fixed** in `demo_orchestrator.py`.
3. **No Scheduler Heartbeat / Rejection UI:** Dashboard didn't show `last_successful_cycle_ist`, `next_cycle_ist`, `cycles_failed`, `last_bar_age_seconds`, or `recent_rejections[]`. → **Fixed** in `auto_trader_loop.py` and **Paper Trading** screen (`TradingAndModeScreens.tsx`).
4. **No Watchdog Crash Recovery:** Background task lacked an outer self-healing retry/backoff wrapper. → **Fixed** in `start_auto_trader_background_task()`.
5. **`risk-events` Cap:** Raised default limit from `100` to `200` (configurable up to `1000`).

## 4. Note on Risk Limit (Why `₹250` Was NOT Silently Weakened)

Per safety policy, the system **never** lowers stop-loss validity or raises risk limits behind the user's back. If you explicitly want automated **PAPER** trades to execute on ATM `SENSEX`/`NIFTY`/`BANKNIFTY` options during testing, you must explicitly adjust `max_risk_per_trade_inr` (e.g., to `₹1,200–₹1,500` **in PAPER mode only**) via the **Risk Management** screen — keeping **`LIVE_TRADING_ENABLED=false`**.
