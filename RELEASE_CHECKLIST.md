# RELEASE CHECKLIST — MANDATORY LIVE TRADING GATES

> **Warning:** Passing these 10 gates is a **minimum prerequisite**, **not** proof of future profitability. Live trading remains hard-disabled until every gate is verified and explicitly signed off.

| Gate # | Requirement | Status | Evidence / Blocker |
| --- | --- | --- | --- |
| **1** | Complete functional and integration testing | **IN PROGRESS** | Core engine Pytest suite passing; Playwright E2E pending |
| **2** | Verify all critical risk controls | **PARTIAL** | Charge/sizing/daily/max-pos/kill-switch unit & integration tests passing; broker-side verification pending |
| **3** | Complete realistic historical backtesting | **PENDING** | Needs verified historical option premium dataset (Phase 8) |
| **4** | Complete out-of-sample validation | **PENDING** | Chronological WFA + Monte Carlo (Phase 8–9) |
| **5** | Complete at least 20 trading days of forward paper testing | **PENDING** | 0 / 20 trading days completed (Phase 13) |
| **6** | Record 50–100 verified paper trades without forcing frequency | **PENDING** | 0 / 50–100 verified paper trades (Phase 13) |
| **7** | Demonstrate positive net expectancy after costs | **PENDING** | Requires verified paper/OOS trade sample |
| **8** | Review maximum drawdown and strategy stability | **PENDING** | Requires verified sample |
| **9** | Verify applicable regulatory (SEBI/NSE/BSE) & broker requirements | **PENDING** | Static IP, API licensing, algo compliance checks required |
| **10** | Obtain explicit user approval | **PENDING** | Must remain locked until human sign-off |

**Current Live Execution Status:** **`LOCKED / DISABLED` (`LIVE_TRADING_ENABLED=false`)**
