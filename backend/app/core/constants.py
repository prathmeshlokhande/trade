"""Core constants, operating modes, and Indian market definitions."""

from enum import Enum
from datetime import time, timezone, timedelta

IST = timezone(timedelta(hours=5, minutes=30), name="IST")

MARKET_OPEN_IST = time(9, 15)
MARKET_CLOSE_IST = time(15, 30)
DEFAULT_SQUAREOFF_IST = time(15, 15)


class TradingMode(str, Enum):
    BACKTEST = "BACKTEST"
    PAPER = "PAPER"
    LIVE = "LIVE"


class DataSource(str, Enum):
    SIMULATED = "SIMULATED"
    CSV_REPLAY = "CSV_REPLAY"
    GROWW = "GROWW"
    ANGEL_ONE = "ANGEL_ONE"
    UPSTOX = "UPSTOX"


class VerificationStatus(str, Enum):
    SIMULATED = "SIMULATED"
    VERIFIED = "VERIFIED"
    UNVERIFIED = "UNVERIFIED"


class SignalAction(str, Enum):
    BUY_CALL = "BUY CALL"
    BUY_PUT = "BUY PUT"
    HOLD = "HOLD"
    EXIT = "EXIT"
    NO_TRADE = "NO TRADE"


SUPPORTED_TIMEFRAMES = ("1m", "3m", "5m", "15m", "30m", "1h")

STRATEGY_CATALOG = [
    ("TREND_FOLLOWING", "Trend Following", "Trend", {"fast_ma": 20, "slow_ma": 50}),
    ("MOMENTUM", "Momentum Trading", "Momentum", {"roc_period": 10, "threshold": 0.6}),
    ("ORB", "Opening Range Breakout", "Breakout", {"range_minutes": 15}),
    ("SR_BREAKOUT", "Support & Resistance Breakout", "Breakout", {"lookback": 20}),
    ("VWAP", "VWAP Trading", "Intraday Value", {"band_std": 1.0}),
    ("EMA_CROSSOVER", "EMA Crossover", "Trend", {"fast_ema": 9, "slow_ema": 21}),
    ("RSI_DIVERGENCE", "RSI Divergence", "Reversal", {"rsi_period": 14, "swing_lookback": 5}),
    ("MACD", "MACD Strategy", "Momentum", {"fast": 12, "slow": 26, "signal": 9}),
    ("SUPERTREND", "Supertrend Strategy", "Trend", {"period": 10, "multiplier": 3.0}),
    ("BOLLINGER_BANDS", "Bollinger Bands", "Volatility", {"period": 20, "std_dev": 2.0}),
    ("ATR_VOLATILITY", "ATR-Based Volatility Strategy", "Volatility", {"atr_period": 14, "k": 1.5}),
    ("VOLUME_BREAKOUT", "Volume Breakout", "Volume", {"vol_ma": 20, "spike_mult": 1.8}),
    ("OPTION_CHAIN_OI", "Option Chain OI Analysis", "Derivatives", {"min_oi_change_pct": 10.0}),
    ("PCR_ANALYSIS", "PCR Analysis", "Derivatives", {"bullish_pcr": 1.2, "bearish_pcr": 0.8}),
    ("MEAN_REVERSION", "Mean Reversion", "Reversal", {"zscore_entry": 2.0}),
    ("MARKET_REGIME", "Market Regime Detection", "Regime", {"adx_trend": 25, "vix_high": 18}),
    ("MULTI_TIMEFRAME", "Multi-Timeframe Confirmation", "Confirmation", {"ltf": "5m", "htf": "15m"}),
    ("FALSE_BREAKOUT", "False Breakout Detection", "Filter", {"reclaim_bars": 2}),
    ("VOL_EXPANSION", "Volatility Expansion & Contraction", "Volatility", {"squeeze_percentile": 20}),
    ("ENSEMBLE", "Ensemble Strategy", "Meta", {"min_agreement": 0.6, "validated_only": True}),
]
