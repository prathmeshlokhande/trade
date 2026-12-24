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
    (
        "EMA50_ENGULFING",
        "50 EMA Pullback + Engulfing",
        "Price Action",
        {
            "ema_period": 50,
            "pullback_bars": 1,
            "min_rr": 1.5,
            "max_rr": 3.0,
            "default_rr": 2.0,
            "sl_mode": "SWING",
            "source_video": "https://youtu.be/AmaS1hOvqbU",
        },
    ),
]
