"""Production Market Data routes — ZERO fake, static, or simulated prices.

All market data comes strictly from official read-only Upstox APIs (Analytics Token):
- WebSocket V3 ticks (live NIFTY, BANKNIFTY, SENSEX, India VIX)
- V3 Historical / Intraday OHLC candles
- V2 Option Chain (real LTP, bid/ask, OI, OI change, IV, Greeks, same-expiry PCR)
- Official Instrument Master (complete.json.gz)

When UPSTOX_ANALYTICS_TOKEN is missing or upstream fails, endpoints return explicit
`DATA UNAVAILABLE` / `DISCONNECTED` / `NO VERIFIED OPTION DATA – NO TRADE` payloads.
"""

from datetime import datetime, timezone
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from backend.app.db.models import Instrument
from backend.app.db.session import get_db
from backend.app.engines.market_calendar import KOLKATA_TZ, is_market_open_ist, is_trading_day
from backend.app.engines.technical_analysis import compute_candle_overlays
from backend.app.engines.upstox_market_data import (
    INDEX_INSTRUMENT_KEYS,
    UpstoxReadOnlyClient,
    compute_verified_indicator_snapshot,
    feed_manager,
    parse_upstox_option_chain_response,
)

router = APIRouter(prefix="/api/v1/market", tags=["market"])

_TIMEFRAME_MAP = {
    "1m": ("minutes", 1),
    "3m": ("minutes", 3),
    "5m": ("minutes", 5),
    "15m": ("minutes", 15),
    "30m": ("minutes", 30),
    "1h": ("hours", 1),
}


def get_verified_market_status() -> dict:
    now_ist = datetime.now(KOLKATA_TZ)
    trading_day = is_trading_day(now_ist.date())
    is_open = is_market_open_ist(now_ist)
    if not trading_day:
        label = "HOLIDAY / WEEKEND (IST)"
    elif is_open:
        label = "OPEN (IST)"
    else:
        label = "CLOSED (IST)"
    return {
        "is_open": is_open,
        "is_trading_day": trading_day,
        "status": label,
        "session_hours": "Mon–Fri 09:15 - 15:30 IST",
        "timestamp_ist": now_ist.isoformat(),
    }


@router.get("/instruments")
def list_instruments(db: Session = Depends(get_db)):
    rows = db.query(Instrument).order_by(Instrument.id).all()
    items = []
    for r in rows:
        meta = INDEX_INSTRUMENT_KEYS.get(r.symbol.upper(), {})
        verified = feed_manager.verified_instruments.get(r.symbol.upper())
        items.append(
            {
                "id": r.id,
                "symbol": r.symbol,
                "instrument_key": meta.get("instrument_key"),
                "display_name": r.display_name,
                "exchange": r.exchange,
                "segment": r.segment,
                "instrument_type": r.instrument_type,
                "lot_size": verified["lot_size"] if verified else r.lot_size,
                "tick_size": verified["tick_size"] if verified else r.tick_size,
                "strike_step": r.strike_step,
                "lot_size_verified": bool(verified) or bool(r.lot_size_verified),
                "verified_from_master": bool(verified),
                "is_active": r.is_active,
            }
        )
    return {
        "items": items,
        "instrument_master_loaded": feed_manager.instrument_master_loaded,
        "instrument_master_count": feed_manager.instrument_master_count,
        "note": (
            "Resolved from official Upstox Instrument Master (complete.json.gz)."
            if feed_manager.instrument_master_loaded
            else "Configure UPSTOX_ANALYTICS_TOKEN and load Upstox Instrument Master to verify exact lot sizes and contracts."
        ),
    }


@router.get("/watch")
def market_watch():
    wl = feed_manager.get_watchlist()
    return {
        "market_status": get_verified_market_status(),
        **wl,
    }


@router.get("/status-cards")
def market_status_cards():
    return {
        "market_status": get_verified_market_status(),
        **feed_manager.get_status_cards(),
    }


@router.get("/candles")
def get_candles(
    symbol: str = Query(default="NIFTY"),
    timeframe: str = Query(default="5m"),
    limit: int = Query(default=80, ge=20, le=240),
):
    sym = symbol.upper()
    tf = timeframe if timeframe in _TIMEFRAME_MAP else "5m"
    meta = INDEX_INSTRUMENT_KEYS.get(sym)
    client = UpstoxReadOnlyClient()
    if not meta:
        return {
            "symbol": sym,
            "timeframe": tf,
            "status": "DATA UNAVAILABLE",
            "data_source": "DATA UNAVAILABLE",
            "data_provider": "NONE",
            "is_live_data": False,
            "disclaimer": f"Unsupported instrument symbol: {sym}",
            "candles": [],
            "overlays": None,
            "indicators": None,
        }

    if not client.is_configured():
        return {
            "symbol": sym,
            "instrument_key": meta["instrument_key"],
            "timeframe": tf,
            "status": "DATA UNAVAILABLE",
            "data_source": "DATA UNAVAILABLE",
            "data_provider": "NONE",
            "is_live_data": False,
            "disclaimer": "UPSTOX_ANALYTICS_TOKEN not configured — fake/synthetic candles removed. Set token to load verified Upstox V3 candles.",
            "candles": [],
            "overlays": None,
            "indicators": None,
        }

    unit, interval = _TIMEFRAME_MAP[tf]
    try:
        bars = client.fetch_intraday_candles(meta["instrument_key"], unit=unit, interval=interval)[-limit:]
        if not bars:
            return {
                "symbol": sym,
                "instrument_key": meta["instrument_key"],
                "timeframe": tf,
                "status": "DATA UNAVAILABLE",
                "data_source": "DATA UNAVAILABLE",
                "data_provider": "UPSTOX_V3_REST",
                "is_live_data": False,
                "disclaimer": "No intraday candles returned by Upstox V3 for this session (market may be closed or holiday).",
                "candles": [],
                "overlays": None,
                "indicators": None,
            }
        vix_rec = feed_manager.ticks.get("INDIAVIX")
        oc_rec = feed_manager.option_chain_cache.get(sym)
        overlays = compute_candle_overlays(bars)
        indicators = compute_verified_indicator_snapshot(
            bars,
            vix_ltp=vix_rec.get("ltp") if vix_rec else None,
            option_chain_analytics=oc_rec.get("analytics") if oc_rec else None,
        )
        return {
            "symbol": sym,
            "instrument_key": meta["instrument_key"],
            "timeframe": tf,
            "status": "VERIFIED LIVE" if is_market_open_ist() else "DELAYED",
            "data_source": "VERIFIED LIVE" if is_market_open_ist() else "DELAYED",
            "data_provider": "UPSTOX_V3_REST",
            "is_live_data": is_market_open_ist(),
            "disclaimer": "Official Upstox V3 OHLC candles with exchange timestamps.",
            "candles": bars,
            "overlays": overlays,
            "indicators": indicators,
        }
    except Exception as exc:
        return {
            "symbol": sym,
            "instrument_key": meta["instrument_key"],
            "timeframe": tf,
            "status": "DISCONNECTED",
            "data_source": "DISCONNECTED",
            "data_provider": "UPSTOX_V3_REST",
            "is_live_data": False,
            "disclaimer": f"Upstox V3 candle fetch failed: {type(exc).__name__}: {exc}",
            "candles": [],
            "overlays": None,
            "indicators": None,
        }


@router.get("/option-chain")
def get_option_chain(
    symbol: str = Query(default="NIFTY"),
    expiry: str | None = Query(default=None),
):
    sym = symbol.upper()
    meta = INDEX_INSTRUMENT_KEYS.get(sym)
    client = UpstoxReadOnlyClient()
    if not meta or sym == "INDIAVIX":
        return {
            "symbol": sym,
            "spot_price": None,
            "atm_strike": None,
            "expiry_date": expiry,
            "pcr_oi": None,
            "pcr_consistent_expiry": False,
            "status": "DATA UNAVAILABLE",
            "data_source": "DATA UNAVAILABLE",
            "data_provider": "NONE",
            "is_live_data": False,
            "timestamp_ist": datetime.now(KOLKATA_TZ).isoformat(),
            "disclaimer": "NO VERIFIED OPTION DATA – NO TRADE",
            "rows": [],
            "analytics": None,
        }

    if not client.is_configured():
        return {
            "symbol": sym,
            "instrument_key": meta["instrument_key"],
            "spot_price": None,
            "atm_strike": None,
            "expiry_date": expiry,
            "pcr_oi": None,
            "pcr_consistent_expiry": False,
            "status": "DATA UNAVAILABLE",
            "data_source": "DATA UNAVAILABLE",
            "data_provider": "NONE",
            "is_live_data": False,
            "timestamp_ist": datetime.now(KOLKATA_TZ).isoformat(),
            "disclaimer": "NO VERIFIED OPTION DATA – NO TRADE. Synthetic option chains and Black-Scholes proxies are disabled in production. Set UPSTOX_ANALYTICS_TOKEN.",
            "rows": [],
            "analytics": None,
        }

    try:
        raw = client.fetch_option_chain(meta["instrument_key"], expiry_date=expiry or "current_week")
        parsed = parse_upstox_option_chain_response(sym, raw, now_utc=datetime.now(timezone.utc))
        if parsed.get("rows"):
            feed_manager.option_chain_cache[sym] = parsed
        return parsed
    except Exception as exc:
        return {
            "symbol": sym,
            "instrument_key": meta["instrument_key"],
            "spot_price": None,
            "atm_strike": None,
            "expiry_date": expiry,
            "pcr_oi": None,
            "pcr_consistent_expiry": False,
            "status": "DISCONNECTED",
            "data_source": "DISCONNECTED",
            "data_provider": "UPSTOX_V2_REST",
            "is_live_data": False,
            "timestamp_ist": datetime.now(KOLKATA_TZ).isoformat(),
            "disclaimer": f"NO VERIFIED OPTION DATA – NO TRADE ({type(exc).__name__}: {exc})",
            "rows": [],
            "analytics": None,
        }


@router.get("/indicators")
def get_verified_indicators(symbol: str = Query(default="NIFTY"), timeframe: str = Query(default="5m")):
    c = get_candles(symbol=symbol, timeframe=timeframe, limit=90)
    return {
        "symbol": symbol.upper(),
        "timeframe": timeframe,
        "status": c["status"],
        "data_provider": c["data_provider"],
        "is_live_data": c["is_live_data"],
        "indicators": c.get("indicators"),
        "disclaimer": c["disclaimer"],
    }
