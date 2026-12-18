"""WebSocket stream delivering live system status & clearly labeled SIMULATED ticks."""

import asyncio
from datetime import datetime
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from backend.app.core.constants import IST
from backend.app.db.session import SessionLocal
from backend.app.services.market_data import generate_simulated_watchlist, get_market_status_ist
from backend.app.services.risk_service import get_setting

router = APIRouter()


@router.websocket("/ws/stream")
async def websocket_stream(websocket: WebSocket):
    await websocket.accept()
    seq = 0
    try:
        while True:
            db = SessionLocal()
            try:
                kill_active = bool(get_setting(db, "kill_switch_active", False))
                mode = str(get_setting(db, "trading_mode", "PAPER"))
            finally:
                db.close()

            envelope = {
                "type": "market_update",
                "mode": "HALTED" if kill_active else mode,
                "kill_switch_active": kill_active,
                "data_source": "SIMULATED",
                "is_live_data": False,
                "timestamp_ist": datetime.now(IST).isoformat(),
                "market_status": get_market_status_ist(),
                "payload": generate_simulated_watchlist(tick_seq=seq),
            }
            await websocket.send_json(envelope)
            seq += 1
            await asyncio.sleep(3)
    except WebSocketDisconnect:
        return
