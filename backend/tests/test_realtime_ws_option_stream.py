"""End-to-end runtime tests proving real-time open-trade visibility BEFORE market close:
1. Dynamic Upstox V3 WS option contract subscription on entry.
2. Live option tick -> immediate DB MTM update -> instant /ws/stream push.
3. Trailing stop update -> visible live before close.
4. Close -> immediate unsubscribe, move to history, exact net P&L/charges reconciliation & EOD summary.
5. Verified live lot_size on closed trades (no stale 75/20 leak).
"""

from datetime import datetime, timedelta, timezone
from fastapi.testclient import TestClient

from backend.app.engines.paper_research import (
    _last_ws_mtm_write_ts,
    _open_position_instrument_keys,
    submit_research_entry,
    tick_research_position,
    update_open_position_from_ws_tick,
)
from backend.app.engines.upstox_market_data import feed_manager
import backend.app.db.session as db_session_mod


def test_realtime_ws_option_subscription_mtm_push_and_close_lifecycle(client: TestClient, db_session, monkeypatch):
    import backend.app.engines.market_calendar as mc_mod

    monkeypatch.setattr(mc_mod, "is_market_open_ist", lambda _dt=None: True)
    # Ensure update_open_position_from_ws_tick uses the same test SQLite session factory.
    orig_session_local = db_session_mod.SessionLocal
    monkeypatch.setattr(
        db_session_mod,
        "SessionLocal",
        lambda: db_session,
    )
    # Prevent closing the shared fixture session inside update_open_position_from_ws_tick.
    orig_close = db_session.close
    monkeypatch.setattr(db_session, "close", lambda: None)
    feed_manager.reset_for_tests()
    _open_position_instrument_keys.clear()
    _last_ws_mtm_write_ts.clear()
    feed_manager.verified_instruments["NIFTY"] = {"lot_size": 65, "tick_size": 0.05, "nearest_expiry": "2026-12-30"}

    try:
        now = datetime(2026, 12, 29, 5, 0, tzinfo=timezone.utc)  # 10:30 IST (market open)
        opt_key = "NSE_FO|99999"

        # 1. Open trade -> immediately subscribes option contract on Upstox WS V3!
        entry = submit_research_entry(
            db_session,
            symbol="NIFTY",
            option_type="CE",
            strike=25300.0,
            expiry_date="2026-12-30",
            entry_price=100.0,
            technical_stop_loss=90.0,
            bid=99.5,
            ask=100.5,
            volume=10000,
            open_interest=50000,
            strategy_code="EMA50_ENGULFING",
            data_source_label="UPSTOX_V2_REST",
            exchange_timestamp=now,
            instrument_key=opt_key,
            now_utc=now,
            _allow_test_fixture=True,
        )
        assert entry["accepted"] is True
        pos_id = entry["position_id"]
        assert opt_key in feed_manager.active_option_subscriptions
        assert opt_key in feed_manager._pending_sub_keys

        # 2. Wire callback and ingest a fresh real-format Upstox V3 option tick (+28.50 pts!).
        tick_now = datetime.now(timezone.utc)
        feed_manager.on_option_tick = update_open_position_from_ws_tick
        accepted = feed_manager.ingest_feed_response(
            {
                "currentTs": int(tick_now.timestamp() * 1000),
                "feeds": {
                    opt_key: {
                        "fullFeed": {
                            "marketFF": {
                                "ltpc": {"ltp": 128.50, "ltt": int(tick_now.timestamp() * 1000)},
                                "exchangeTimestamp": int(tick_now.timestamp() * 1000),
                            }
                        }
                    }
                },
            },
            provider_name="UPSTOX_V3_WS",
            now_utc=tick_now,
        )
        assert accepted == 1

        # 3. Verify open trade IMMEDIATELY reflects live premium & unrealized P&L via REST & /ws/stream!
        lp = client.get("/api/v1/trading/live-paper?mode=PAPER_RESEARCH").json()
        assert lp["summary"]["open_positions"] == 1
        assert lp["summary"]["closed_positions"] == 0  # open trade never counted as closed!
        assert lp["summary"]["winning_trades"] == 0
        assert lp["summary"]["open_trade_feed_mode"] == "UPSTOX_V3_WS_LIVE"
        ot = lp["open_trades"][0]
        assert ot["current_price"] == 128.5
        assert ot["quantity"] == 65
        assert ot["lot_size"] == 65
        assert ot["unrealized_gross_pnl"] == round(28.5 * 65, 2)
        assert ot["estimated_net_pnl"] < ot["unrealized_gross_pnl"]
        assert ot["feed_mode"] == "UPSTOX_V3_WS_LIVE"

        # 4. Verify WebSocket /ws/stream?mode=PAPER_RESEARCH pushes live_paper directly!
        with client.websocket_connect("/ws/stream?mode=PAPER_RESEARCH") as ws:
            msg = ws.receive_json()
            assert msg["type"] == "market_update"
            assert msg["open_trades_count"] == 1
            assert msg["live_paper"]["open_trades"][0]["current_price"] == 128.5
            assert msg["live_paper"]["open_trades"][0]["unrealized_gross_pnl"] == round(28.5 * 65, 2)

        # 5. Update trailing stop while open -> visible immediately before market close!
        t_res = tick_research_position(
            db_session,
            pos_id,
            132.0,
            atr_option=6.0,
            exit_method="HYBRID_TRAILING",
            now_utc=now + timedelta(minutes=2),
        )
        assert t_res["trailing_stop"] >= 90.0
        lp_trail = client.get("/api/v1/trading/live-paper?mode=PAPER_RESEARCH").json()
        assert lp_trail["open_trades"][0]["trailing_stop"] == t_res["trailing_stop"]
        assert lp_trail["open_trades"][0]["current_price"] == 132.0

        # 6. Close trade -> immediately unsubscribed, moved to history, exact verified lot_size=65 & reconciled!
        c_res = tick_research_position(
            db_session,
            pos_id,
            130.0,
            exit_method="HYBRID_TRAILING",
            now_utc=datetime(2026, 12, 29, 9, 46, tzinfo=timezone.utc),  # 15:16 IST
        )
        assert c_res["action"] == "CLOSED"
        assert opt_key not in feed_manager.active_option_subscriptions
        assert opt_key in feed_manager._pending_unsub_keys

        lp_done = client.get("/api/v1/trading/live-paper?mode=PAPER_RESEARCH").json()
        assert lp_done["summary"]["open_positions"] == 0
        assert lp_done["summary"]["closed_positions"] == 1
        assert lp_done["summary"]["reconciliation_ok"] is True
        assert lp_done["all_trades"][0]["lot_size"] == 65  # verified live lot size, NOT stale 75!
        assert lp_done["all_trades"][0]["quantity"] == 65
        assert lp_done["eod_summary"]["daily_capital_balance"] == round(25000.0 + c_res["net_pnl"], 2)

        # Strict isolation check: PAPER and DEMO must remain completely untouched.
        assert client.get("/api/v1/trading/live-paper?mode=PAPER").json()["summary"]["total_trades"] == 0
        assert client.get("/api/v1/trading/live-paper?mode=DEMO").json()["summary"]["total_trades"] == 0
    finally:
        monkeypatch.setattr(db_session_mod, "SessionLocal", orig_session_local)
        monkeypatch.setattr(db_session, "close", orig_close)
        feed_manager.reset_for_tests()
        _open_position_instrument_keys.clear()
        _last_ws_mtm_write_ts.clear()
