"""WebSocket stream delivering live system status & strictly verified Upstox V3 market state.

NEVER emits synthetic / simulated index ticks on the production WebSocket stream.
"""

import asyncio
from datetime import datetime
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from backend.app.api.routes.market import get_verified_market_status
from backend.app.core.constants import IST
from backend.app.db.session import SessionLocal
from backend.app.engines.upstox_market_data import feed_manager
from backend.app.services.risk_service import get_setting

router = APIRouter()


@router.websocket("/ws/stream")
async def websocket_stream(websocket: WebSocket):
    await websocket.accept()
    try:
        while True:
            db = SessionLocal()
            try:
                kill_active = bool(get_setting(db, "kill_switch_active", False))
                mode = str(get_setting(db, "trading_mode", "PAPER"))
            finally:
                db.close()

            wl = feed_manager.get_watchlist()
            envelope = {
                "type": "market_update",
                "mode": "HALTED" if kill_active else mode,
                "kill_switch_active": kill_active,
                "data_source": wl["status"],
                "data_provider": wl["data_provider"],
                "is_live_data": wl["is_live_data"],
                "ws_connected": wl["ws_connected"],
                "ws_state": wl["ws_state"],
                "timestamp_ist": datetime.now(IST).isoformat(),
                "market_status": get_verified_market_status(),
                "payload": wl["items"],
            }
            await websocket.send_json(envelope)
            await asyncio.sleep(3)
    except WebSocketDisconnect:
        return
