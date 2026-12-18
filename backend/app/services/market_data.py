"""Broker-independent market data interface + clearly labeled SIMULATED provider.

IMPORTANT: Simulated quotes, candles, and option chain rows are deterministic synthetic
placeholders generated ONLY for UI/architecture verification during Phase 1-2.
They MUST NEVER be used to generate real trading signals or represent real market prices.
"""

from datetime import datetime, timedelta
import math
import random
from typing import Any

from backend.app.core.constants import DataSource, IST, MARKET_CLOSE_IST, MARKET_OPEN_IST

BASE_SPOT = {
    "NIFTY": 24150.0,
    "BANKNIFTY": 51850.0,
    "SENSEX": 79600.0,
}

STRIKE_STEP = {
    "NIFTY": 50,
    "BANKNIFTY": 100,
    "SENSEX": 100,
}

TIMEFRAME_SECONDS = {
    "1m": 60,
    "3m": 180,
    "5m": 300,
    "15m": 900,
    "30m": 1800,
    "1h": 3600,
}


def get_market_status_ist(now_ist: datetime | None = None) -> dict[str, Any]:
    now = now_ist or datetime.now(IST)
    is_weekday = now.weekday() < 5
    current_t = now.time()
    is_open = is_weekday and (MARKET_OPEN_IST <= current_t <= MARKET_CLOSE_IST)
    return {
        "is_open": is_open,
        "status": "OPEN (IST)" if is_open else "CLOSED (IST)",
        "session_hours": "09:15 - 15:30 IST",
        "timestamp_ist": now.isoformat(),
    }


def _next_weekly_expiry(symbol: str) -> str:
    now = datetime.now(IST).date()
    # Reference weekday placeholders only (verify exact exchange schedule with broker API).
    target_weekday = 4 if symbol == "SENSEX" else 3
    days_ahead = (target_weekday - now.weekday()) % 7
    if days_ahead == 0:
        days_ahead = 7
    return (now + timedelta(days=days_ahead)).isoformat()


def generate_simulated_watchlist(tick_seq: int = 0) -> list[dict[str, Any]]:
    now = datetime.now(IST)
    quotes = []
    for idx, symbol in enumerate(("NIFTY", "BANKNIFTY", "SENSEX")):
        base = BASE_SPOT[symbol]
        wave = math.sin((tick_seq + idx * 3) / 4.0) * (base * 0.0008)
        ltp = round(base + wave, 2)
        change = round(wave, 2)
        change_pct = round((change / base) * 100, 2)
        quotes.append(
            {
                "symbol": symbol,
                "exchange": "BSE" if symbol == "SENSEX" else "NSE",
                "ltp": ltp,
                "change": change,
                "change_pct": change_pct,
                "bid": round(ltp - 0.5, 2),
                "ask": round(ltp + 0.5, 2),
                "india_vix_ref": round(13.8 + math.cos(tick_seq / 5.0) * 0.35, 2),
                "data_source": DataSource.SIMULATED.value,
                "is_live_data": False,
                "freshness_seconds": 0,
                "timestamp_ist": now.isoformat(),
                "disclaimer": "SIMULATED PLACEHOLDER — NOT REAL EXCHANGE DATA",
            }
        )
    return quotes


def generate_simulated_candles(symbol: str, timeframe: str = "5m", limit: int = 80) -> dict[str, Any]:
    sym = symbol.upper() if symbol.upper() in BASE_SPOT else "NIFTY"
    tf = timeframe if timeframe in TIMEFRAME_SECONDS else "5m"
    step_s = TIMEFRAME_SECONDS[tf]
    limit = max(20, min(limit, 240))

    # Deterministic per symbol + timeframe so charts stay stable across reloads.
    rng = random.Random(f"SIM-{sym}-{tf}")
    base = BASE_SPOT[sym]
    end_ts = int(datetime.now(IST).timestamp())
    end_ts -= end_ts % step_s
    start_ts = end_ts - step_s * limit

    price = base * 0.996
    candles = []
    for i in range(limit):
        ts = start_ts + i * step_s
        drift = rng.uniform(-base * 0.0012, base * 0.0013)
        o = round(price, 2)
        c = round(o + drift, 2)
        wick_up = abs(rng.gauss(0, base * 0.0005))
        wick_dn = abs(rng.gauss(0, base * 0.0005))
        h = round(max(o, c) + wick_up, 2)
        l = round(min(o, c) - wick_dn, 2)
        vol = int(rng.uniform(15000, 95000))
        candles.append(
            {
                "time": ts,
                "open": o,
                "high": h,
                "low": l,
                "close": c,
                "volume": vol,
            }
        )
        price = c

    return {
        "symbol": sym,
        "timeframe": tf,
        "data_source": DataSource.SIMULATED.value,
        "is_live_data": False,
        "disclaimer": "SIMULATED SYNTHETIC CANDLES — FOR UI TESTING ONLY",
        "candles": candles,
    }


def generate_simulated_option_chain(symbol: str, expiry: str | None = None) -> dict[str, Any]:
    sym = symbol.upper() if symbol.upper() in BASE_SPOT else "NIFTY"
    step = STRIKE_STEP[sym]
    spot = BASE_SPOT[sym]
    atm = round(spot / step) * step
    exp = expiry or _next_weekly_expiry(sym)
    rng = random.Random(f"OC-{sym}-{exp}")

    rows = []
    total_ce_oi = 0
    total_pe_oi = 0
    for offset in range(-6, 7):
        strike = float(atm + offset * step)
        dist = offset / 6.0
        intrinsic_ce = max(0.0, spot - strike)
        intrinsic_pe = max(0.0, strike - spot)
        time_val = max(12.0, (step * 1.9) * math.exp(-abs(offset) * 0.28))

        ce_ltp = round(intrinsic_ce + time_val * rng.uniform(0.95, 1.05), 2)
        pe_ltp = round(intrinsic_pe + time_val * rng.uniform(0.95, 1.05), 2)
        ce_oi = int(rng.uniform(120000, 950000) * (1.2 if offset >= 0 else 0.7))
        pe_oi = int(rng.uniform(120000, 950000) * (1.2 if offset <= 0 else 0.7))
        total_ce_oi += ce_oi
        total_pe_oi += pe_oi

        ce_delta = round(max(0.05, min(0.95, 0.50 - dist * 0.42)), 2)
        pe_delta = round(ce_delta - 1.0, 2)
        gamma = round(max(0.0002, 0.0018 * math.exp(-abs(offset) * 0.45)), 4)
        theta = round(-time_val * 0.085, 2)
        vega = round(max(2.0, 12.0 * math.exp(-abs(offset) * 0.35)), 2)
        iv = round(13.2 + abs(offset) * 0.55 + rng.uniform(-0.3, 0.3), 2)

        rows.append(
            {
                "strike": strike,
                "is_atm": int(strike) == int(atm),
                "ce": {
                    "ltp": ce_ltp,
                    "bid": round(max(0.05, ce_ltp - 0.5), 2),
                    "ask": round(ce_ltp + 0.5, 2),
                    "volume": int(rng.uniform(8000, 180000)),
                    "oi": ce_oi,
                    "change_in_oi": int(rng.uniform(-45000, 85000)),
                    "iv": iv,
                    "delta": ce_delta,
                    "gamma": gamma,
                    "theta": theta,
                    "vega": vega,
                },
                "pe": {
                    "ltp": pe_ltp,
                    "bid": round(max(0.05, pe_ltp - 0.5), 2),
                    "ask": round(pe_ltp + 0.5, 2),
                    "volume": int(rng.uniform(8000, 180000)),
                    "oi": pe_oi,
                    "change_in_oi": int(rng.uniform(-45000, 85000)),
                    "iv": round(iv + 0.4, 2),
                    "delta": pe_delta,
                    "gamma": gamma,
                    "theta": theta,
                    "vega": vega,
                },
            }
        )

    pcr = round(total_pe_oi / total_ce_oi, 2) if total_ce_oi else 0.0
    return {
        "symbol": sym,
        "spot_price": spot,
        "atm_strike": atm,
        "expiry_date": exp,
        "pcr_oi": pcr,
        "data_source": DataSource.SIMULATED.value,
        "is_live_data": False,
        "timestamp_ist": datetime.now(IST).isoformat(),
        "disclaimer": "SIMULATED OPTION CHAIN — NOT REAL EXCHANGE QUOTES OR GREEKS",
        "rows": rows,
    }
