"""Unit tests for Event Bus, Data Quality, Market Replay, TA, Options Analytics, and Regime."""

from datetime import datetime, timedelta, timezone
import math
import pandas as pd

from backend.app.engines.data_quality import DataQualityEngine
from backend.app.engines.event_bus import Event, EventBus
from backend.app.engines.market_regime import classify_market_regime
from backend.app.engines.market_replay import MarketReplayEngine
from backend.app.engines.options_analytics import analyze_option_chain, black_scholes_greeks
from backend.app.engines.technical_analysis import atr, bollinger_bands, ema, macd, rsi, supertrend, vwap


def test_event_bus_isolates_subscriber_failures():
    bus = EventBus()
    received = []

    def bad_handler(_evt):
        raise RuntimeError("boom")

    def good_handler(evt):
        received.append(evt.payload["x"])

    bus.subscribe("tick", bad_handler)
    bus.subscribe("tick", good_handler)
    delivered = bus.publish(Event(topic="tick", payload={"x": 42}))
    assert delivered == 1
    assert received == [42]
    assert bus.stats()["error_count"] == 1


def test_data_quality_validations():
    dq = DataQualityEngine(max_staleness_seconds=10, max_spread_pct=5.0)
    now = datetime(2026, 12, 18, 9, 30, 0, tzinfo=timezone.utc)

    # Fresh valid tick
    assert dq.validate_tick("NIFTY", 24100.0, now, bid=24099.0, ask=24101.0, now_utc=now).valid
    # Duplicate
    dup = dq.validate_tick("NIFTY", 24100.0, now, bid=24099.0, ask=24101.0, now_utc=now)
    assert not dup.valid and "DUPLICATE_TIMESTAMP" in dup.reason_codes
    # Out of order
    ooo = dq.validate_tick("NIFTY", 24100.0, now - timedelta(seconds=2), now_utc=now)
    assert not ooo.valid and "OUT_OF_ORDER" in ooo.reason_codes
    # Stale
    stale = dq.validate_tick("BANKNIFTY", 51000.0, now - timedelta(seconds=30), now_utc=now)
    assert not stale.valid and "STALE_DATA" in stale.reason_codes
    # Negative price & crossed spread
    bad_q = dq.validate_tick("SENSEX", -1.0, now, bid=105.0, ask=100.0, now_utc=now)
    assert not bad_q.valid and "INVALID_PRICE" in bad_q.reason_codes and "CROSSED_SPREAD" in bad_q.reason_codes

    # OHLC candle check
    assert dq.validate_candle(100, 105, 98, 102, 500).valid
    assert not dq.validate_candle(100, 99, 95, 98, 500).valid

    # Gap detection
    gaps = dq.detect_candle_gaps([1000, 1300, 2200], 300)
    assert len(gaps) == 1 and gaps[0]["missing_bars"] == 2


def test_market_replay_prevents_look_ahead():
    bars = [{"time": 3, "close": 103}, {"time": 1, "close": 101}, {"time": 2, "close": 102}]
    replay = MarketReplayEngine(bars, "NIFTY")
    assert replay.visible_history() == []
    b1 = replay.step()
    assert b1["time"] == 1
    assert len(replay.visible_history()) == 1
    b2 = replay.step()
    assert b2["time"] == 2
    assert [b["time"] for b in replay.visible_history()] == [1, 2]
    assert not replay.is_finished()
    replay.step()
    assert replay.is_finished()
    assert replay.step() is None


def test_black_scholes_greeks_and_put_call_parity():
    s, k, t, sigma, r = 24000.0, 24000.0, 7 / 365.0, 0.14, 0.065
    ce = black_scholes_greeks(s, k, t, sigma, r, "CE")
    pe = black_scholes_greeks(s, k, t, sigma, r, "PE")

    assert 0.0 < ce["delta"] < 1.0
    assert -1.0 < pe["delta"] < 0.0
    assert ce["gamma"] > 0 and pe["gamma"] > 0
    assert ce["vega"] > 0 and pe["vega"] > 0
    assert ce["theta"] < 0 and pe["theta"] < 0
    parity_diff = abs((ce["price"] - pe["price"]) - (s - k * math.exp(-r * t)))
    assert parity_diff < 0.05


def test_option_chain_analytics():
    rows = [
        {"strike": 24000, "ce": {"oi": 1000, "volume": 200}, "pe": {"oi": 3000, "volume": 400}},
        {"strike": 24100, "ce": {"oi": 2000, "volume": 300}, "pe": {"oi": 2000, "volume": 300}},
        {"strike": 24200, "ce": {"oi": 4000, "volume": 500}, "pe": {"oi": 1000, "volume": 100}},
    ]
    res = analyze_option_chain(rows)
    assert res["pcr_oi"] == round(6000 / 7000, 2)
    assert res["call_oi_wall"] == 24200.0
    assert res["put_oi_wall"] == 24000.0
    assert res["max_pain"] == 24100.0


def test_technical_indicators_causal_invariance():
    closes = [100 + i * 0.5 + (1.0 if i % 3 == 0 else -0.3) for i in range(60)]
    df = pd.DataFrame(
        {
            "open": [c - 0.2 for c in closes],
            "high": [c + 1.0 for c in closes],
            "low": [c - 1.0 for c in closes],
            "close": closes,
            "volume": [1000 + i * 10 for i in range(60)],
        }
    )
    e9_full = ema(df["close"], 9)
    e9_prefix = ema(df["close"].iloc[:40], 9)
    assert round(float(e9_full.iloc[39]), 6) == round(float(e9_prefix.iloc[39]), 6)

    r = rsi(df["close"], 14).dropna()
    assert ((r >= 0) & (r <= 100)).all()
    assert (atr(df, 14).dropna() >= 0).all()
    assert (vwap(df).dropna() > 0).all()
    bb = bollinger_bands(df["close"], 20, 2.0)
    assert (bb["upper"].dropna() >= bb["middle"].dropna()).all()
    assert (bb["middle"].dropna() >= bb["lower"].dropna()).all()
    st = supertrend(df, 10, 3.0)
    assert len(st["direction"]) == len(df)
    m = macd(df["close"])
    assert len(m["histogram"]) == len(df)


def test_market_regime_classifier():
    assert classify_market_regime(24200, 24150, 24050, 0.30, vix=13.0)["regime"] == "BULLISH"
    assert classify_market_regime(23900, 23950, 24050, 0.30, vix=13.0)["regime"] == "BEARISH"
    assert classify_market_regime(24000, 24005, 24000, 0.30, vix=13.0)["regime"] == "SIDEWAYS"
    assert classify_market_regime(24000, 24050, 24000, 0.90, vix=24.0)["regime"] == "HIGH_VOLATILITY"
    assert classify_market_regime(24000, 24050, 24000, 0.10, vix=12.0)["regime"] == "LOW_VOLATILITY"
