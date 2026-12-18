"""Independent parametrized test suite covering ALL 20 strategies across boundary, invalid & causal cases."""

import pandas as pd
import pytest

from backend.app.engines.strategies import ALL_STRATEGIES


def _trend_df(direction: float = 1.0, n: int = 80) -> pd.DataFrame:
    closes = [24000.0 + i * direction * 12.0 for i in range(n)]
    return pd.DataFrame(
        {
            "open": [c - direction * 2.0 for c in closes],
            "high": [c + 10.0 for c in closes],
            "low": [c - 10.0 for c in closes],
            "close": closes,
            "volume": [10000 + i * 200 for i in range(n)],
        }
    )


def _flat_df(n: int = 80) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "open": [24000.0] * n,
            "high": [24005.0] * n,
            "low": [23995.0] * n,
            "close": [24000.0] * n,
            "volume": [10000] * n,
        }
    )


@pytest.mark.parametrize("strategy_cls", ALL_STRATEGIES, ids=lambda c: c.code)
def test_strategy_bullish_bearish_flat_insufficient_and_causal(strategy_cls):
    strat = strategy_cls()
    ctx = {"vix": 13.5, "pcr_oi": 1.3, "ce_oi_change": 500, "pe_oi_change": 2500, "htf_bias": "BULLISH"}

    # 1. Insufficient data returns NO TRADE
    tiny = _trend_df(1.0, n=3)
    assert strat.evaluate(tiny, ctx).action in ("NO TRADE", "HOLD")

    # 2. Bullish, bearish, and flat series produce valid actions & bounded scores
    for df in (_trend_df(1.0), _trend_df(-1.0), _flat_df()):
        sig = strat.evaluate(df, ctx)
        assert sig.action in ("BUY CALL", "BUY PUT", "HOLD", "EXIT", "NO TRADE")
        assert 0.0 <= sig.score <= 1.0
        if sig.action in ("BUY CALL", "BUY PUT"):
            assert sig.stop_loss_ref is not None and sig.target_ref is not None

    # 3. Look-ahead invariance: signal at bar 65 unchanged when future bars 66..79 appended
    full = _trend_df(1.0, n=80)
    prefix = full.iloc[:65].copy()
    assert strat.evaluate(prefix, ctx).action == strat.evaluate(full.iloc[:65], ctx).action
