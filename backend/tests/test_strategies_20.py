"""Dedicated test suite for the sole active strategy: 50 EMA Pullback + Engulfing (AmaS1hOvqbU)."""

import pandas as pd

from backend.app.engines.strategies import ALL_STRATEGIES, Ema50PullbackEngulfingStrategy


def _uptrend_with_pullback_engulfing(n: int = 60) -> pd.DataFrame:
    rows = []
    px = 24000.0
    for i in range(n - 2):
        o = px
        c = px + 8.0
        rows.append({"open": o, "high": c + 2.0, "low": o - 2.0, "close": c, "volume": 10000})
        px = c
    # Pullback bar (bearish candle above EMA50)
    rows.append({"open": px, "high": px + 2.0, "low": px - 14.0, "close": px - 12.0, "volume": 9000})
    # Bullish engulfing trigger bar
    rows.append({"open": px - 13.0, "high": px + 6.0, "low": px - 15.0, "close": px + 5.0, "volume": 18000})
    return pd.DataFrame(rows)


def _downtrend_with_pullback_engulfing(n: int = 60) -> pd.DataFrame:
    rows = []
    px = 25000.0
    for i in range(n - 2):
        o = px
        c = px - 8.0
        rows.append({"open": o, "high": o + 2.0, "low": c - 2.0, "close": c, "volume": 10000})
        px = c
    # Pullback bar (bullish candle below EMA50)
    rows.append({"open": px, "high": px + 14.0, "low": px - 2.0, "close": px + 12.0, "volume": 9000})
    # Bearish engulfing trigger bar
    rows.append({"open": px + 13.0, "high": px + 15.0, "low": px - 6.0, "close": px - 5.0, "volume": 18000})
    return pd.DataFrame(rows)


def _flat_df(n: int = 60) -> pd.DataFrame:
    return pd.DataFrame({"open": [24000.0] * n, "high": [24005.0] * n, "low": [23995.0] * n, "close": [24000.0] * n, "volume": [10000] * n})


def test_only_ema50_engulfing_is_registered():
    assert len(ALL_STRATEGIES) == 1
    assert ALL_STRATEGIES[0] is Ema50PullbackEngulfingStrategy
    assert ALL_STRATEGIES[0].code == "EMA50_ENGULFING"


def test_ema50_engulfing_bullish_bearish_flat_and_rr_bounds():
    strat = Ema50PullbackEngulfingStrategy({"default_rr": 2.0})
    assert strat.evaluate(_uptrend_with_pullback_engulfing(10)).action == "NO TRADE"
    assert strat.evaluate(_flat_df()).action == "NO TRADE"

    bull = strat.evaluate(_uptrend_with_pullback_engulfing())
    assert bull.action == "BUY CALL"
    assert bull.stop_loss_ref < bull.entry_ref < bull.target_ref
    rr_bull = (bull.target_ref - bull.entry_ref) / (bull.entry_ref - bull.stop_loss_ref)
    assert 1.9 <= rr_bull <= 2.1

    bear = strat.evaluate(_downtrend_with_pullback_engulfing())
    assert bear.action == "BUY PUT"
    assert bear.stop_loss_ref > bear.entry_ref > bear.target_ref
    rr_bear = (bear.entry_ref - bear.target_ref) / (bear.stop_loss_ref - bear.entry_ref)
    assert 1.9 <= rr_bear <= 2.1

    # R:R clamps strictly inside [1.5, 3.0]
    sig_lo = Ema50PullbackEngulfingStrategy({"default_rr": 0.5}).evaluate(_uptrend_with_pullback_engulfing())
    sig_hi = Ema50PullbackEngulfingStrategy({"default_rr": 5.0}).evaluate(_uptrend_with_pullback_engulfing())
    assert abs(((sig_lo.target_ref - sig_lo.entry_ref) / (sig_lo.entry_ref - sig_lo.stop_loss_ref)) - 1.5) < 0.05
    assert abs(((sig_hi.target_ref - sig_hi.entry_ref) / (sig_hi.entry_ref - sig_hi.stop_loss_ref)) - 3.0) < 0.05
