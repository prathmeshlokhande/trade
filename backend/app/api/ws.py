"""WebSocket stream delivering live system status, verified Upstox V3 market state & live open trades.

NEVER emits synthetic / simulated index ticks on the production WebSocket stream.
Pushes every 1s while any position is OPEN and every 3s when flat.
"""

import asyncio
from datetime import datetime
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from backend.app.api.routes.market import get_verified_market_status
from backend.app.core.constants import IST
from backend.app.db.session import SessionLocal
from backend.app.engines.paper_research import build_live_paper_snapshot
from backend.app.engines.upstox_market_data import feed_manager
from backend.app.services.risk_service import get_setting

router = APIRouter()


@router.websocket("/ws/stream")
async def websocket_stream(websocket: WebSocket):
    await websocket.accept()
    req_mode = str(websocket.query_params.get("mode") or "PAPER_RESEARCH").upper()
    if req_mode not in ("PAPER_RESEARCH", "PAPER", "DEMO"):
        req_mode = "PAPER_RESEARCH"
    try:
        while True:
            db = SessionLocal()
            try:
                kill_active = bool(get_setting(db, "kill_switch_active", False))
                mode = str(get_setting(db, "trading_mode", "PAPER"))
                live_paper = build_live_paper_snapshot(db, req_mode)
            finally:
                db.close()

            wl = feed_manager.get_watchlist()
            open_cnt = int(live_paper["summary"]["open_positions"])
            envelope = {
                "type": "market_update",
                "mode": "HALTED" if kill_active else mode,
                "selected_mode": req_mode,
                "kill_switch_active": kill_active,
                "data_source": wl["status"],
                "data_provider": wl["data_provider"],
                "is_live_data": wl["is_live_data"],
                "ws_connected": wl["ws_connected"],
                "ws_state": wl["ws_state"],
                "open_trades_count": open_cnt,
                "timestamp_ist": datetime.now(IST).isoformat(),
                "market_status": get_verified_market_status(),
                "payload": wl["items"],
                "live_paper": live_paper,
            }
            await websocket.send_json(envelope)
            # Push 1s when a trade is actively open so option premium & unrealized P&L stream live!
            await asyncio.sleep(1.0 if open_cnt > 0 else 3.0)
    except WebSocketDisconnect:
        return
