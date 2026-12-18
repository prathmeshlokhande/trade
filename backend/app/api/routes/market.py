"""Market data routes (instruments, watchlist, candles, option chain).

All returned sample quotes are strictly labeled SIMULATED until an authorized
live/historical data feed is configured in Phase 3.
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from backend.app.db.models import Instrument
from backend.app.db.session import get_db
from backend.app.engines.options_analytics import analyze_option_chain
from backend.app.engines.technical_analysis import compute_candle_overlays
from backend.app.services.market_data import (
    generate_simulated_candles,
    generate_simulated_option_chain,
    generate_simulated_watchlist,
    get_market_status_ist,
)

router = APIRouter(prefix="/api/v1/market", tags=["market"])


@router.get("/instruments")
def list_instruments(db: Session = Depends(get_db)):
    rows = db.query(Instrument).order_by(Instrument.id).all()
    return {
        "items": [
            {
                "id": r.id,
                "symbol": r.symbol,
                "display_name": r.display_name,
                "exchange": r.exchange,
                "segment": r.segment,
                "instrument_type": r.instrument_type,
                "lot_size": r.lot_size,
                "tick_size": r.tick_size,
                "strike_step": r.strike_step,
                "lot_size_verified": r.lot_size_verified,
                "is_active": r.is_active,
            }
            for r in rows
        ],
        "note": "Seeded lot sizes are reference placeholders pending broker instrument master verification.",
    }


@router.get("/watch")
def market_watch():
    return {
        "market_status": get_market_status_ist(),
        "data_source": "SIMULATED",
        "is_live_data": False,
        "items": generate_simulated_watchlist(tick_seq=0),
    }


@router.get("/candles")
def get_candles(
    symbol: str = Query(default="NIFTY"),
    timeframe: str = Query(default="5m"),
    limit: int = Query(default=80, ge=20, le=240),
):
    payload = generate_simulated_candles(symbol=symbol, timeframe=timeframe, limit=limit)
    payload["overlays"] = compute_candle_overlays(payload["candles"])
    return payload


@router.get("/option-chain")
def get_option_chain(
    symbol: str = Query(default="NIFTY"),
    expiry: str | None = Query(default=None),
):
    payload = generate_simulated_option_chain(symbol=symbol, expiry=expiry)
    payload["analytics"] = analyze_option_chain(payload["rows"])
    return payload
