"""Pure NumPy/Pandas Technical Analysis Engine (strictly causal — zero look-ahead)."""

import numpy as np
import pandas as pd


def _as_float_series(values: list[float] | pd.Series) -> pd.Series:
    return pd.Series(values, dtype="float64") if not isinstance(values, pd.Series) else values.astype("float64")


def sma(values: list[float] | pd.Series, period: int) -> pd.Series:
    return _as_float_series(values).rolling(window=period, min_periods=period).mean()


def ema(values: list[float] | pd.Series, period: int) -> pd.Series:
    return _as_float_series(values).ewm(span=period, adjust=False, min_periods=period).mean()


def rsi(values: list[float] | pd.Series, period: int = 14) -> pd.Series:
    s = _as_float_series(values)
    delta = s.diff()
    gain = delta.clip(lower=0.0)
    loss = -delta.clip(upper=0.0)
    avg_gain = gain.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    avg_loss = loss.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    rs = avg_gain / avg_loss.replace(0.0, np.nan)
    result = 100.0 - (100.0 / (1.0 + rs))
    return result.fillna(100.0).where(~avg_gain.isna(), np.nan)


def atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    high = df["high"].astype("float64")
    low = df["low"].astype("float64")
    prev_close = df["close"].astype("float64").shift(1)
    tr = pd.concat(
        [
            high - low,
            (high - prev_close).abs(),
            (low - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    return tr.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()


def vwap(df: pd.DataFrame) -> pd.Series:
    typical = (df["high"].astype("float64") + df["low"].astype("float64") + df["close"].astype("float64")) / 3.0
    vol = df["volume"].astype("float64").clip(lower=0.0)
    cum_pv = (typical * vol).cumsum()
    cum_vol = vol.cumsum().replace(0.0, np.nan)
    return cum_pv / cum_vol


def bollinger_bands(values: list[float] | pd.Series, period: int = 20, std_dev: float = 2.0) -> dict[str, pd.Series]:
    s = _as_float_series(values)
    mid = s.rolling(window=period, min_periods=period).mean()
    std = s.rolling(window=period, min_periods=period).std(ddof=0)
    return {
        "middle": mid,
        "upper": mid + std_dev * std,
        "lower": mid - std_dev * std,
    }


def macd(values: list[float] | pd.Series, fast: int = 12, slow: int = 26, signal_period: int = 9) -> dict[str, pd.Series]:
    s = _as_float_series(values)
    macd_line = ema(s, fast) - ema(s, slow)
    signal_line = macd_line.ewm(span=signal_period, adjust=False, min_periods=signal_period).mean()
    return {
        "macd": macd_line,
        "signal": signal_line,
        "histogram": macd_line - signal_line,
    }


def supertrend(df: pd.DataFrame, period: int = 10, multiplier: float = 3.0) -> dict[str, pd.Series]:
    hl2 = (df["high"].astype("float64") + df["low"].astype("float64")) / 2.0
    atr_s = atr(df, period)
    upper_band = hl2 + multiplier * atr_s
    lower_band = hl2 - multiplier * atr_s
    close = df["close"].astype("float64")

    n = len(df)
    final_upper = upper_band.to_numpy(copy=True)
    final_lower = lower_band.to_numpy(copy=True)
    direction = np.ones(n, dtype="int64")
    st_line = np.full(n, np.nan, dtype="float64")

    for i in range(1, n):
        if np.isnan(atr_s.iloc[i]):
            continue
        if not np.isnan(final_upper[i - 1]):
            if upper_band.iloc[i] < final_upper[i - 1] or close.iloc[i - 1] > final_upper[i - 1]:
                final_upper[i] = upper_band.iloc[i]
            else:
                final_upper[i] = final_upper[i - 1]
        if not np.isnan(final_lower[i - 1]):
            if lower_band.iloc[i] > final_lower[i - 1] or close.iloc[i - 1] < final_lower[i - 1]:
                final_lower[i] = lower_band.iloc[i]
            else:
                final_lower[i] = final_lower[i - 1]

        prev_dir = direction[i - 1]
        if prev_dir == 1 and close.iloc[i] < final_lower[i]:
            direction[i] = -1
        elif prev_dir == -1 and close.iloc[i] > final_upper[i]:
            direction[i] = 1
        else:
            direction[i] = prev_dir

        st_line[i] = final_lower[i] if direction[i] == 1 else final_upper[i]

    return {
        "supertrend": pd.Series(st_line, index=df.index),
        "direction": pd.Series(direction, index=df.index),
    }


def compute_candle_overlays(candles: list[dict]) -> dict[str, list[dict]]:
    """Compute chart overlays (EMA9, EMA21, VWAP, Bollinger Bands) for UI rendering."""
    if not candles:
        return {"ema9": [], "ema21": [], "vwap": [], "bb_upper": [], "bb_lower": []}
    df = pd.DataFrame(candles)
    ema9 = ema(df["close"], 9)
    ema21 = ema(df["close"], 21)
    vwap_s = vwap(df)
    bb = bollinger_bands(df["close"], 20, 2.0)

    def _serialize(series: pd.Series) -> list[dict]:
        out = []
        for idx, val in enumerate(series):
            if pd.notna(val) and np.isfinite(val):
                out.append({"time": int(df["time"].iloc[idx]), "value": round(float(val), 2)})
        return out

    return {
        "ema9": _serialize(ema9),
        "ema21": _serialize(ema21),
        "vwap": _serialize(vwap_s),
        "bb_upper": _serialize(bb["upper"]),
        "bb_lower": _serialize(bb["lower"]),
    }
