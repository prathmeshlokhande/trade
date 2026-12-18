# STRATEGY DOCUMENTATION — AI ALGO TRADING PRO

> **Principle:** Combining more indicators does not guarantee better expectancy. Every strategy must be independently implemented, unit-tested, and validated out-of-sample (Phase 4 & Phase 8) before being eligible for the Ensemble Strategy.

All 20 strategies are registered in the `strategies` database table in Phase 2 as configurable modules (`status: "PLANNED_PHASE_4"`, `is_implemented: false`, `is_enabled: false` by default).

| # | Code | Name | Category | Planned Role |
| --- | --- | --- | --- | --- |
| 1 | `TREND_FOLLOWING` | Trend Following | Trend | Ride sustained directional moves aligned with HTF structure |
| 2 | `MOMENTUM` | Momentum Trading | Momentum | Capture high-velocity directional expansions |
| 3 | `ORB` | Opening Range Breakout | Breakout | Trade confirmed breaks outside opening session range |
| 4 | `SR_BREAKOUT` | Support & Resistance Breakout | Breakout | React to validated swing high/low level breaks |
| 5 | `VWAP` | VWAP Trading | Intraday Value | Bias & pullback entries around session VWAP |
| 6 | `EMA_CROSSOVER` | EMA Crossover | Trend | Fast/slow EMA cross with HTF trend filter |
| 7 | `RSI_DIVERGENCE` | RSI Divergence | Reversal | Regular/hidden RSI divergence near key zones |
| 8 | `MACD` | MACD Strategy | Momentum | Histogram/signal crossover with volatility filter |
| 9 | `SUPERTREND` | Supertrend Strategy | Trend | ATR-band directional flips & trailing reference |
| 10 | `BOLLINGER_BANDS` | Bollinger Bands | Volatility | Squeeze breakouts and outer-band exhaustion |
| 11 | `ATR_VOLATILITY` | ATR-Based Volatility Strategy | Volatility | Dynamic breakout thresholds scaled by ATR |
| 12 | `VOLUME_BREAKOUT` | Volume Breakout | Volume | Confirm price breaks with relative volume spikes |
| 13 | `OPTION_CHAIN_OI` | Option Chain OI Analysis | Derivatives | Max-pain, call/put writing walls, OI shifts |
| 14 | `PCR_ANALYSIS` | PCR Analysis | Derivatives | Intraday Put-Call Ratio trend & extremes |
| 15 | `MEAN_REVERSION` | Mean Reversion | Reversal | Fade overextended moves strictly in sideways regimes |
| 16 | `MARKET_REGIME` | Market Regime Detection | Regime | Classify Bullish / Bearish / Sideways / High-Vol / Low-Vol / Uncertain |
| 17 | `MULTI_TIMEFRAME` | Multi-Timeframe Confirmation | Confirmation | Align 1m/3m/5m triggers with 15m/30m/1h context |
| 18 | `FALSE_BREAKOUT` | False Breakout Detection | Filter | Reject liquidity sweeps & failed range breaks |
| 19 | `VOL_EXPANSION` | Volatility Expansion & Contraction | Volatility | Identify compression→expansion transitions |
| 20 | `ENSEMBLE` | Ensemble Strategy | Meta | Regime-weighted vote of validated sub-strategies only |

## Signal Output Contract

Every future signal produced by the Decision Engine must include:
- `action`: `BUY CALL` | `BUY PUT` | `HOLD` | `EXIT` | `NO TRADE`
- `signal_score`: Uncalibrated numeric score (**never** labeled as win probability)
- `market_regime`, `timeframe`, `justification`, `risk_factors`, `rejection_reason`
- `data_source` & `verification_status`
