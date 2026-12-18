# TEST CASES — AI ALGO TRADING PRO

| Test ID | Req ID | Category | Description | Expected Outcome | Status |
| --- | --- | --- | --- | --- | --- |
| `TC-DB-001` | `REQ-HM-001` | DB | All 19 ORM tables + `schema_migrations` created cleanly | Schema matches spec; WAL & FK enabled | Automated |
| `TC-DB-002` | `REQ-HM-001` | DB | Idempotent seeding & migration runner | Re-running does not duplicate records | Automated |
| `TC-MD-001` | `REQ-MD-001` | API | Market watch, candles, option chain labeled `SIMULATED` | `is_live_data == False`, `data_source == "SIMULATED"` | Automated |
| `TC-DQ-001` | `REQ-DQ-001` | Unit | Reject stale tick beyond `max_staleness_seconds` | `valid=False`, code `STALE_DATA` | Automated |
| `TC-DQ-002` | `REQ-DQ-001` | Unit | Reject duplicate tick/candle timestamp | `valid=False`, code `DUPLICATE_TIMESTAMP` | Automated |
| `TC-DQ-003` | `REQ-DQ-001` | Unit | Reject out-of-order exchange timestamp | `valid=False`, code `OUT_OF_ORDER` | Automated |
| `TC-DQ-004` | `REQ-DQ-001` | Unit | Reject negative/zero prices & crossed bid/ask | `valid=False`, `INVALID_PRICE`/`CROSSED_SPREAD` | Automated |
| `TC-DQ-005` | `REQ-DQ-001` | Unit | Reject invalid OHLC candle (`high < open/close`, `low > open/close`) | `valid=False`, `INVALID_OHLC` | Automated |
| `TC-DQ-006` | `REQ-DQ-001` | Unit | Detect missing candle gap | Gap count & timestamps reported | Automated |
| `TC-MR-001` | `REQ-MR-001` | Unit | Chronological Market Replay prevents future leakage | History slice length equals `step_index + 1` | Automated |
| `TC-OA-001` | `REQ-OA-001` | Unit | Black-Scholes CE/PE Greeks within mathematical bounds | `0 < Δ_CE < 1`, `-1 < Δ_PE < 0`, `Γ > 0`, `ν > 0`, `Θ < 0` | Automated |
| `TC-OA-002` | `REQ-OA-001` | Unit | Put-Call Parity sanity check | `|C - P - (S - K*e^-rT)| < 0.05` | Automated |
| `TC-OA-003` | `REQ-OA-001` | Unit | PCR & Max Pain calculation deterministic | Accurate ratio & strike | Automated |
| `TC-TA-001` | `REQ-TA-001` | Unit | EMA, SMA, RSI, ATR bounds & determinism | RSI in `[0, 100]`, ATR >= 0 | Automated |
| `TC-TA-002` | `REQ-TA-001` | Unit | VWAP, Bollinger Bands, Supertrend, MACD | `upper >= middle >= lower`, finite outputs | Automated |
| `TC-TA-003` | `REQ-TA-001` | Unit | No look-ahead invariance (prefix test) | Indicator at `t` unchanged when bars `> t` appended | Automated |
| `TC-RG-001` | `REQ-RG-001` | Unit | Regime classification across bullish/bearish/sideways/high-vol | Expected regime enum returned | Automated |
| `TC-TC-001` | `REQ-TC-001` | Unit | Statutory NSE/BSE option buying cost breakdown | Positive itemized brokerage, STT, exch, SEBI, stamp, GST | Automated |
| `TC-TC-002` | `REQ-TC-001` | Unit | Breakeven points > 0 and net R:R lower than gross R:R | Confirmed cost drag reflected | Automated |
| `TC-PS-001` | `REQ-PS-001` | Unit | 1 lot exceeding INR 250 budget returns `NO TRADE` without narrowing SL | `lots=0`, `quantity=0`, `decision="NO TRADE"` | Automated |
| `TC-PS-002` | `REQ-PS-001` | Unit | Valid affordable lot rounds down strictly to lot multiple | `quantity % lot_size == 0` | Automated |
| `TC-SV-001` | `REQ-SV-001` | Unit | Rejects simulated data in LIVE mode, low liquidity, wide spread, < 1:2 net R:R | `approved=False` with explicit reasons | Automated |
| `TC-SV-002` | `REQ-SV-001` | Unit | Approves clean synthetic PAPER setup satisfying all checks | `approved=True`, `net_rr >= 2.0` | Automated |
| `TC-OM-001` | `REQ-OM-001` | Unit | Valid order FSM transitions (`NEW→SUBMITTED→PARTIAL_FILL→FILLED`) | State transitions succeed | Automated |
| `TC-OM-002` | `REQ-OM-001` | Unit | Reject illegal state transition (`FILLED→SUBMITTED`) | Raises `InvalidOrderTransitionError` | Automated |
| `TC-OM-003` | `REQ-OM-001` | Unit | Duplicate idempotency key returns existing order without duplicating | Same `order_id` returned | Automated |
| `TC-OM-004` | `REQ-OM-001` | Unit | `UNKNOWN` status blocks blind retry | `can_retry=False` | Automated |
| `TC-OM-005` | `REQ-OM-001` | Unit | Restart recovery loads open/pending/unknown orders from DB | Recovered snapshot matches DB | Automated |
| `TC-PT-001` | `REQ-PT-001` | Integration | Full paper trade entry → trailing/BE SL → target exit → ledger update | Accurate net P&L after charges persisted | Automated |
| `TC-PT-002` | `REQ-PT-001` | Integration | Blocks 2nd simultaneous position | Rejected with `MAX_SIMULTANEOUS_POSITIONS` | Automated |
| `TC-PT-003` | `REQ-PT-001` | Integration | Blocks 3rd trade in same day & daily loss breach | Rejected with `MAX_TRADES_PER_DAY` / `DAILY_LOSS_LIMIT` | Automated |
| `TC-PT-004` | `REQ-PT-001` | Integration | EOD square-off exits open position at 15:15 IST | `exit_reason="EOD_SQUAREOFF"` | Automated |
| `TC-EB-001` | `REQ-EB-001` | Unit | Event bus isolates failing subscriber and tracks error count | Other subscribers still receive event | Automated |
| `TC-HM-001` | `REQ-HM-001` | API | `/api/v1/system/health-detail` returns 10 release gates & DB status | HTTP 200, live locked | Automated |
| `TC-LV-001` | `REQ-LV-001` | Security | Live activation blocked HTTP `403` + audit log | Verified | Automated |
| `TC-UI-001` | `REQ-UI-001` | Build | TypeScript strict check + Vite production bundle | 0 errors | Automated |
