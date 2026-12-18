# STRATEGY REGISTRY — AI ALGO TRADING PRO

> **Policy:** Every strategy is versioned, isolated, and must pass independent out-of-sample testing before being eligible for Ensemble voting. Optimized parameters are **never** auto-deployed to live trading.

| ID | Code | Version | Category | Regime Fit | Implementation | Independent Test |
| --- | --- | --- | --- | --- | --- | --- |
| `STR-01` | `TREND_FOLLOWING` | 0.1.0 | Trend | Bullish / Bearish | Registered (Phase 4) | Pending |
| `STR-02` | `MOMENTUM` | 0.1.0 | Momentum | Bullish / Bearish / High Vol | Registered (Phase 4) | Pending |
| `STR-03` | `ORB` | 0.1.0 | Breakout | Opening Trend | Registered (Phase 4) | Pending |
| `STR-04` | `SR_BREAKOUT` | 0.1.0 | Breakout | Trending / Expansion | Registered (Phase 4) | Pending |
| `STR-05` | `VWAP` | 0.1.0 | Intraday Value | Bullish / Bearish / Sideways | Indicator ready (`technical_analysis.py`) | Pending |
| `STR-06` | `EMA_CROSSOVER` | 0.1.0 | Trend | Bullish / Bearish | Indicator ready (`technical_analysis.py`) | Pending |
| `STR-07` | `RSI_DIVERGENCE` | 0.1.0 | Reversal | Exhaustion / Sideways | Indicator ready (`technical_analysis.py`) | Pending |
| `STR-08` | `MACD` | 0.1.0 | Momentum | Bullish / Bearish | Indicator ready (`technical_analysis.py`) | Pending |
| `STR-09` | `SUPERTREND` | 0.1.0 | Trend | Trending | Indicator ready (`technical_analysis.py`) | Pending |
| `STR-10` | `BOLLINGER_BANDS` | 0.1.0 | Volatility | Squeeze / Mean Reversion | Indicator ready (`technical_analysis.py`) | Pending |
| `STR-11` | `ATR_VOLATILITY` | 0.1.0 | Volatility | High / Expanding Vol | Indicator ready (`technical_analysis.py`) | Pending |
| `STR-12` | `VOLUME_BREAKOUT` | 0.1.0 | Volume | Breakout | Registered (Phase 4) | Pending |
| `STR-13` | `OPTION_CHAIN_OI` | 0.1.0 | Derivatives | Any | Analytics ready (`options_analytics.py`) | Pending |
| `STR-14` | `PCR_ANALYSIS` | 0.1.0 | Derivatives | Any | Analytics ready (`options_analytics.py`) | Pending |
| `STR-15` | `MEAN_REVERSION` | 0.1.0 | Reversal | Sideways / Low Vol | Registered (Phase 4) | Pending |
| `STR-16` | `MARKET_REGIME` | 1.0.0 | Regime | All | **Implemented (`market_regime.py`)** | `TC-RG-001` |
| `STR-17` | `MULTI_TIMEFRAME` | 0.1.0 | Confirmation | All | Registered (Phase 4) | Pending |
| `STR-18` | `FALSE_BREAKOUT` | 0.1.0 | Filter | Any | Registered (Phase 4) | Pending |
| `STR-19` | `VOL_EXPANSION` | 0.1.0 | Volatility | Low → High Vol | Registered (Phase 4) | Pending |
| `STR-20` | `ENSEMBLE` | 0.1.0 | Meta | Regime-weighted | Registered (Phase 4) | Pending |
