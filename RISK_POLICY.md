# RISK POLICY — AI ALGO TRADING PRO (v2.0)

## 1. Non-Negotiable Capital Protection Rules

| Rule ID | Parameter | Default | Enforcement Layer |
| --- | --- | --- | --- |
| `RISK-01` | Starting Virtual Capital | INR 25,000 | `capital_ledger` |
| `RISK-02` | Maximum Planned Risk per Trade | INR 250 (1.0%) | `position_sizing.py` & `signal_validation.py` |
| `RISK-03` | Maximum Planned Daily Loss | INR 500 (2.0%) | `paper_trading.py` / Risk Gate |
| `RISK-04` | Maximum Trades per Day | 2 | `paper_trading.py` / Risk Gate |
| `RISK-05` | Minimum Net Risk-Reward Ratio | 1 : 2.0 (after all costs) | `signal_validation.py` |
| `RISK-06` | Maximum Simultaneous Positions | 1 | `paper_trading.py` / OMS Gate |
| `RISK-07` | Instrument Permission | Long CE/PE Options Buying Only | `signal_validation.py` |
| `RISK-08` | Overnight Carry | Strictly Forbidden (square-off 15:15 IST) | `paper_trading.py` EOD trigger |
| `RISK-09` | Averaging Down / Martingale | Strictly Forbidden | Hard policy |
| `RISK-10` | Forced Trades / Unauthorized Leverage | Strictly Forbidden | Hard policy |

## 2. Deterministic Indian Options Transaction Cost Model (`engines/charges.py`)

> Rates are configurable reference parameters representing standard discount-broker NSE/BSE index option buying schedules. Always verify current brokerage, STT, GST, stamp duty, SEBI, and exchange schedules before forward paper or live trading.

- **Brokerage:** INR 20 per executed order (INR 40 round-trip default, configurable).
- **STT (Options):** 0.1% on sell-side premium turnover (reference schedule; verify current Finance Act rate).
- **Exchange Transaction Charges:** NSE ~0.03503% / BSE ~0.0325% on premium turnover (configurable).
- **SEBI Turnover Charges:** INR 10 per crore (0.0001%).
- **Stamp Duty:** 0.003% on buy-side turnover.
- **GST:** 18% on `(Brokerage + Exchange Transaction Charges + SEBI Charges)`.
- **Bid-Ask Spread & Slippage:** Explicitly modeled per lot on entry and exit.

## 3. Hard Safety Invariants

1. **Never Narrow a Valid Stop Loss:** If `1 lot × (entry - SL) + round_trip_costs > max_risk_per_trade_inr`, return **`NO TRADE`**.
2. **Stop-Loss Execution Is Not Guaranteed:** Gaps, freezes, or liquidity shocks can produce slippage beyond planned risk.
3. **Unknown Order Status Freezes Retries:** Never blindly re-submit an order whose broker status is `UNKNOWN`.
4. **Live Risk Limits Never Auto-Scale:** Only explicit human approval + verified drawdown review can adjust live limits.
