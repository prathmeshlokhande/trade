"""Tests for:
1. Safe idempotent migration of the verified 7-trade historical snapshot (`backups/historical_snapshot_2026_12_29.json`).
2. Strict separation of `index_feed` vs `option_feed` status & staleness (connected index WS != live option ticks).
3. Mandatory 15:15 IST entry cutoff & EOD square-off enforcement.
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import pytest

from backend.app.engines.paper_research import (
    _last_ws_mtm_write_ts,
    _open_position_instrument_keys,
    build_live_paper_snapshot,
    submit_research_entry,
    tick_research_position,
)
from backend.app.engines.upstox_market_data import feed_manager
from scripts.migrate_to_postgres import migrate


SNAPSHOT_PATH = Path("backups/historical_snapshot_2026_12_29.json")


def test_migrate_verified_7_trade_snapshot_and_idempotency(tmp_path: Path):
    if not SNAPSHOT_PATH.exists():
        pytest.skip("Local snapshot backups/historical_snapshot_2026_12_29.json not present.")
    target_db = tmp_path / "migrated_target.db"
    target_url = f"sqlite:///{target_db}"

    # First migration into empty DB
    rep1 = migrate(target_url=target_url, source_snapshot=str(SNAPSHOT_PATH))
    pr = rep1["after"]["PAPER_RESEARCH"]
    assert pr["trades"] == 7
    assert pr["orders"] == 7
    assert pr["positions"] == 7
    assert pr["ledger_rows"] == 8
    assert pr["gross_pnl"] == 1484.45
    assert pr["charges"] == 764.57
    assert pr["net_pnl"] == 719.88
    assert pr["closing_balance"] == 25719.88
    # Strict isolation: PAPER and DEMO stay untouched
    assert rep1["after"]["PAPER"]["trades"] == 0
    assert rep1["after"]["DEMO"]["trades"] == 0

    # Second migration must be 100% idempotent (0 duplicates added!)
    rep2 = migrate(target_url=target_url, source_snapshot=str(SNAPSHOT_PATH))
    assert rep2["restored"] == {"capital_ledger": 0, "orders": 0, "positions": 0, "trades": 0}
    assert rep2["after"]["PAPER_RESEARCH"]["trades"] == 7
    assert rep2["after"]["PAPER_RESEARCH"]["closing_balance"] == 25719.88


def test_separate_index_feed_and_option_feed_status_never_spoofs_live(db_session, monkeypatch):
    import backend.app.engines.market_calendar as mc_mod

    monkeypatch.setattr(mc_mod, "is_market_open_ist", lambda _dt=None: True)
    feed_manager.reset_for_tests()
    _open_position_instrument_keys.clear()
    _last_ws_mtm_write_ts.clear()

    try:
        # Simulate connected Index WS with NO option tick yet.
        feed_manager.ws_connected = True
        feed_manager.ws_state = "CONNECTED"
        now = datetime(2026, 12, 29, 5, 0, tzinfo=timezone.utc)  # 10:30 IST (within trading session)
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
            instrument_key="NSE_FO|77777",
            now_utc=now,
            _allow_test_fixture=True,
        )
        assert entry["accepted"] is True

        # Case A: Connected index WS, missing option tick -> DATA UNAVAILABLE (NOT live!)
        snap_missing = build_live_paper_snapshot(db_session, "PAPER_RESEARCH")
        assert snap_missing["feed_status"]["index_feed"]["ws_connected"] is True
        assert snap_missing["feed_status"]["option_feed"]["status"] == "DATA UNAVAILABLE"
        assert snap_missing["feed_status"]["option_feed"]["is_stale_or_unavailable"] is True
        assert snap_missing["open_trades"][0]["option_feed_status"] == "DATA UNAVAILABLE"

        # Case B: Stale option tick (45s old) -> STALE (never reused as live!)
        stale_ts = datetime.now(timezone.utc) - timedelta(seconds=45)
        feed_manager.ticks["NSE_FO|77777"] = {
            "ltp": 110.0,
            "exchange_timestamp": stale_ts.isoformat(),
            "server_received_timestamp": stale_ts.isoformat(),
            "data_provider": "UPSTOX_V3_WS",
        }
        snap_stale = build_live_paper_snapshot(db_session, "PAPER_RESEARCH")
        assert snap_stale["feed_status"]["option_feed"]["status"] == "STALE"
        assert snap_stale["feed_status"]["option_feed"]["is_stale_or_unavailable"] is True
        assert snap_stale["open_trades"][0]["option_tick_age_seconds"] >= 40.0

        # Case C: Fresh option tick (1s old) during market hours -> VERIFIED LIVE
        fresh_ts = datetime.now(timezone.utc) - timedelta(seconds=1)
        feed_manager.ticks["NSE_FO|77777"] = {
            "ltp": 115.0,
            "exchange_timestamp": fresh_ts.isoformat(),
            "server_received_timestamp": fresh_ts.isoformat(),
            "data_provider": "UPSTOX_V3_WS",
        }
        snap_live = build_live_paper_snapshot(db_session, "PAPER_RESEARCH")
        assert snap_live["feed_status"]["option_feed"]["status"] == "VERIFIED LIVE"
        assert snap_live["feed_status"]["option_feed"]["is_stale_or_unavailable"] is False
    finally:
        feed_manager.reset_for_tests()
        _open_position_instrument_keys.clear()
        _last_ws_mtm_write_ts.clear()


def test_eod_1515_blocks_new_entry_and_exits_open_position(db_session):
    eod_dt = datetime(2026, 12, 29, 9, 45, 1, tzinfo=timezone.utc)  # 15:15:01 IST
    blocked = submit_research_entry(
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
        exchange_timestamp=eod_dt,
        now_utc=eod_dt,
        _allow_test_fixture=True,
    )
    assert blocked["accepted"] is False
    assert "EOD_ENTRY_CUTOFF_1515" in blocked["rejection_reasons"]

    entry_dt = datetime(2026, 12, 29, 9, 30, 0, tzinfo=timezone.utc)  # 15:00:00 IST
    opened = submit_research_entry(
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
        exchange_timestamp=entry_dt,
        now_utc=entry_dt,
        _allow_test_fixture=True,
    )
    assert opened["accepted"] is True
    closed = tick_research_position(db_session, opened["position_id"], 104.0, now_utc=eod_dt)
    assert closed["action"] == "CLOSED"
    assert closed["exit_reason"] == "EOD_SQUAREOFF"
