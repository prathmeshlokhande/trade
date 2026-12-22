"""Comprehensive QA suite for zero-fake-data policy & Upstox V3 Read-Only Market Data Engine."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import struct

from backend.app.engines.signal_validation import validate_trade_setup
from backend.app.engines.upstox_market_data import (
    INDEX_INSTRUMENT_KEYS,
    UpstoxReadOnlyClient,
    UpstoxV3FeedManager,
    classify_feed_status,
    compute_verified_indicator_snapshot,
    decode_upstox_v3_feed_response,
    detect_provider_conflict,
    parse_upstox_option_chain_response,
)


def _varint(val: int) -> bytes:
    out = bytearray()
    while True:
        b = val & 0x7F
        val >>= 7
        if val:
            out.append(b | 0x80)
        else:
            out.append(b)
            break
    return bytes(out)


def _ld(field_num: int, payload: bytes) -> bytes:
    return _varint((field_num << 3) | 2) + _varint(len(payload)) + payload


def _f64(field_num: int, val: float) -> bytes:
    return _varint((field_num << 3) | 1) + struct.pack("<d", val)


def _vi(field_num: int, val: int) -> bytes:
    return _varint((field_num << 3) | 0) + _varint(val)


def _encode_sample_v3_index_frame(key: str, ltp: float, cp: float, ts_ms: int) -> bytes:
    ltpc = _f64(1, ltp) + _vi(2, ts_ms) + _f64(4, cp)
    index_ff = _ld(1, ltpc) + _vi(3, ts_ms)
    full_feed = _ld(2, index_ff)
    feed = _ld(2, full_feed)
    entry = _ld(1, key.encode("utf-8")) + _ld(2, feed)
    return _vi(1, 1) + _ld(2, entry) + _vi(3, ts_ms)


def test_fake_snapshot_and_standalone_fallback_removed():
    root = Path(__file__).resolve().parents[2]
    assert not (root / "frontend" / "src" / "lib" / "realSnapshot.json").exists()
    assert not (root / "frontend" / "src" / "lib" / "standaloneFallback.ts").exists()
    api_ts = (root / "frontend" / "src" / "lib" / "api.ts").read_text(encoding="utf-8")
    assert "standaloneFallback" not in api_ts
    assert "realSnapshot" not in api_ts


def test_correct_and_incorrect_instrument_mapping():
    master = [
        {"instrument_key": "NSE_INDEX|Nifty 50", "name": "NIFTY", "exchange": "NSE_INDEX"},
        {"instrument_key": "NSE_INDEX|Nifty Bank", "name": "BANKNIFTY", "exchange": "NSE_INDEX"},
        {"instrument_key": "BSE_INDEX|SENSEX", "name": "SENSEX", "exchange": "BSE_INDEX"},
        {
            "instrument_key": "NSE_FO|99999",
            "trading_symbol": "NIFTY26DEC24000CE",
            "underlying_symbol": "NIFTY",
            "underlying_key": "NSE_INDEX|Nifty 50",
            "exchange": "NSE_FO",
            "instrument_type": "CE",
            "strike_price": 24000,
            "expiry": int(datetime(2026, 12, 31, 9, 0, tzinfo=timezone.utc).timestamp() * 1000),
            "lot_size": 75,
            "tick_size": 0.05,
        },
        {
            "instrument_key": "NSE_FO|11111",
            "trading_symbol": "NIFTY20EXPIREDCE",
            "underlying_symbol": "NIFTY",
            "exchange": "NSE_FO",
            "instrument_type": "CE",
            "strike_price": 12000,
            "expiry": int(datetime(2020, 12, 31, 9, 0, tzinfo=timezone.utc).timestamp() * 1000),
            "lot_size": 75,
            "tick_size": 0.05,
        },
    ]
    assert UpstoxReadOnlyClient.resolve_index_key(master, "NIFTY")["instrument_key"] == INDEX_INSTRUMENT_KEYS["NIFTY"]["instrument_key"]
    assert UpstoxReadOnlyClient.resolve_index_key(master, "UNKNOWN_IDX") is None

    opts = UpstoxReadOnlyClient.resolve_option_contracts(master, "NIFTY", as_of=datetime(2026, 12, 22).date())
    assert len(opts) == 1
    assert opts[0]["instrument_key"] == "NSE_FO|99999"
    assert opts[0]["lot_size"] == 75
    assert opts[0]["verified_from_master"] is True


def test_protobuf_v3_decoding_duplicate_ticks_and_reconnect():
    now_ms = int(datetime(2026, 12, 22, 5, 0, 0, tzinfo=timezone.utc).timestamp() * 1000)  # 10:30 IST
    frame = _encode_sample_v3_index_frame("NSE_INDEX|Nifty 50", 24321.55, 24200.0, now_ms)
    decoded = decode_upstox_v3_feed_response(frame)
    assert "NSE_INDEX|Nifty 50" in decoded["feeds"]
    assert decoded["feeds"]["NSE_INDEX|Nifty 50"]["fullFeed"]["indexFF"]["ltpc"]["ltp"] == 24321.55

    mgr = UpstoxV3FeedManager()
    mgr.client = UpstoxReadOnlyClient(token="dummy-test-token")
    mgr.ws_connected = True
    recv = datetime(2026, 12, 22, 5, 0, 2, tzinfo=timezone.utc)
    assert mgr.ingest_feed_response(decoded, server_received_ts=recv, now_utc=recv) == 1
    # Duplicate tick (identical exchange timestamp) MUST be rejected!
    assert mgr.ingest_feed_response(decoded, server_received_ts=recv, now_utc=recv) == 0
    assert mgr.duplicate_ticks_rejected == 1

    wl = mgr.get_watchlist(now_utc=recv)
    nifty = next(i for i in wl["items"] if i["symbol"] == "NIFTY")
    assert nifty["status"] == "VERIFIED LIVE"
    assert nifty["is_live_data"] is True
    assert nifty["data_age_seconds"] == 2.0

    # Disconnect WS during market hours -> MUST flip to DISCONNECTED (never VERIFIED LIVE)
    mgr.ws_connected = False
    wl_disc = mgr.get_watchlist(now_utc=recv)
    nifty_disc = next(i for i in wl_disc["items"] if i["symbol"] == "NIFTY")
    assert nifty_disc["status"] == "DISCONNECTED"
    assert nifty_disc["is_live_data"] is False

    # Restart / recovery reset clears cache cleanly with zero fake data
    mgr.reset_for_tests()
    assert mgr.get_watchlist(now_utc=recv)["items"][0]["ltp"] is None


def test_freshness_timestamp_holiday_closed_conflict_and_simulated_guards():
    open_now = datetime(2026, 12, 22, 5, 0, 0, tzinfo=timezone.utc)  # Tue 10:30 IST
    closed_now = datetime(2026, 12, 22, 13, 0, 0, tzinfo=timezone.utc)  # Tue 18:30 IST
    holiday_now = datetime(2026, 12, 25, 5, 0, 0, tzinfo=timezone.utc)  # Christmas

    # Stale data
    r_stale = classify_feed_status(
        ltp=24000.0, data_provider="UPSTOX_V3_WS", exchange_ts=open_now - timedelta(seconds=120),
        now_utc=open_now, ws_connected=True, token_configured=True,
    )
    assert r_stale["status"] == "STALE" and r_stale["is_live_data"] is False

    # Missing exchange timestamp
    r_nots = classify_feed_status(
        ltp=24000.0, data_provider="UPSTOX_V3_WS", exchange_ts=None,
        now_utc=open_now, ws_connected=True, token_configured=True,
    )
    assert r_nots["status"] == "STALE" and r_nots["is_live_data"] is False

    # Market closed / Holiday -> NEVER VERIFIED LIVE
    r_closed = classify_feed_status(
        ltp=24000.0, data_provider="UPSTOX_V3_WS", exchange_ts=closed_now - timedelta(seconds=2),
        now_utc=closed_now, ws_connected=True, token_configured=True,
    )
    assert r_closed["status"] == "DELAYED" and r_closed["is_live_data"] is False

    r_hol = classify_feed_status(
        ltp=24000.0, data_provider="UPSTOX_V3_WS", exchange_ts=holiday_now - timedelta(seconds=2),
        now_utc=holiday_now, ws_connected=True, token_configured=True,
    )
    assert r_hol["status"] == "DELAYED" and r_hol["is_live_data"] is False

    # Simulated data accidentally marked live -> forced SIMULATED
    r_sim = classify_feed_status(
        ltp=24000.0, data_provider="SIMULATED_OPTION_PROXY", exchange_ts=open_now,
        now_utc=open_now, ws_connected=True, token_configured=True, is_simulated=True,
    )
    assert r_sim["status"] == "SIMULATED" and r_sim["is_live_data"] is False

    # Provider conflict detection
    assert detect_provider_conflict(24000.0, 24500.0) is True
    assert detect_provider_conflict(24000.0, 24010.0) is False
    r_conf = classify_feed_status(
        ltp=24000.0, data_provider="UPSTOX_V3_WS", exchange_ts=open_now,
        now_utc=open_now, ws_connected=True, token_configured=True, has_conflict=True,
    )
    assert r_conf["status"] == "DATA_CONFLICT" and r_conf["is_live_data"] is False

    # Missing option premium
    r_miss = classify_feed_status(
        ltp=None, data_provider="UPSTOX_V2_REST", exchange_ts=open_now,
        now_utc=open_now, ws_connected=True, token_configured=True,
    )
    assert r_miss["status"] == "DATA UNAVAILABLE" and r_miss["is_live_data"] is False


def test_signal_validation_rejects_all_unsafe_data_conditions():
    open_now = datetime(2026, 12, 22, 5, 0, 0, tzinfo=timezone.utc)
    res = validate_trade_setup(
        mode="PAPER",
        data_source="SIMULATED_OPTION_PROXY",
        is_live_data=False,
        kill_switch_active=False,
        option_type="CE",
        entry_price=100.0,
        stop_loss_price=95.0,
        target_price=115.0,
        bid=None,
        ask=None,
        volume=10000,
        open_interest=None,
        lot_size=0,
        lot_size_verified=False,
        available_capital=25000.0,
        max_risk_inr=500.0,
        min_net_rr=1.5,
        daily_loss_so_far=0.0,
        max_daily_loss_inr=1000.0,
        trades_today=0,
        max_trades_per_day=2,
        open_positions_count=0,
        max_simultaneous_positions=1,
        expiry_date="2020-01-01",
        exchange_timestamp=None,
        require_verified_live=True,
        check_market_hours=True,
        data_conflict=True,
        now_utc=datetime(2026, 12, 25, 5, 0, 0, tzinfo=timezone.utc),  # Christmas holiday
    )
    assert res["approved"] is False
    reasons = set(res["rejection_reasons"])
    for expected in (
        "DATA_CONFLICT",
        "SIMULATED_OPTION_PREMIUM_FORBIDDEN",
        "DATA_NOT_VERIFIED_LIVE",
        "MISSING_EXCHANGE_TIMESTAMP",
        "MARKET_CLOSED_OR_HOLIDAY",
        "EXPIRED_CONTRACT",
        "INVALID_LOT_SIZE",
        "MISSING_OPEN_INTEREST",
        "MISSING_BID_ASK",
    ):
        assert expected in reasons, f"Missing expected rejection reason: {expected}"


def test_option_chain_parser_and_same_expiry_pcr():
    mixed_payload = {
        "data": [
            {"strike_price": 24000, "expiry": "2026-12-24", "underlying_spot_price": 24010, "call_options": {"market_data": {"ltp": 120, "oi": 100000, "volume": 5000}}, "put_options": {"market_data": {"ltp": 110, "oi": 120000, "volume": 6000}}},
            {"strike_price": 24050, "expiry": "2026-12-31", "underlying_spot_price": 24010, "call_options": {"market_data": {"ltp": 90, "oi": 50000, "volume": 2000}}, "put_options": {"market_data": {"ltp": 140, "oi": 70000, "volume": 3000}}},
        ]
    }
    mixed = parse_upstox_option_chain_response("NIFTY", mixed_payload)
    assert mixed["pcr_consistent_expiry"] is False
    assert mixed["pcr_oi"] is None

    clean_payload = {
        "data": [
            {"strike_price": 24000, "expiry": "2026-12-24", "underlying_spot_price": 24010, "call_options": {"market_data": {"ltp": 120, "bid_price": 119.5, "ask_price": 120.5, "oi": 100000, "prev_oi": 90000, "volume": 5000}, "option_greeks": {"iv": 13.5, "delta": 0.51}}, "put_options": {"market_data": {"ltp": 110, "bid_price": 109.5, "ask_price": 110.5, "oi": 120000, "prev_oi": 100000, "volume": 6000}, "option_greeks": {"iv": 14.0, "delta": -0.49}}},
        ]
    }
    clean = parse_upstox_option_chain_response("NIFTY", clean_payload)
    assert clean["pcr_consistent_expiry"] is True
    assert clean["pcr_oi"] == 1.2
    assert clean["rows"][0]["ce"]["change_in_oi"] == 10000

    empty_ind = compute_verified_indicator_snapshot([])
    assert empty_ind["vwap"] is None and empty_ind["rsi14"] is None


def test_status_cards_endpoint_never_returns_fake_values(client):
    res = client.get("/api/v1/market/status-cards")
    assert res.status_code == 200
    body = res.json()
    assert body["nifty"]["ltp"] is None
    assert body["banknifty"]["ltp"] is None
    assert body["sensex"]["ltp"] is None
    assert body["india_vix"]["ltp"] is None
    assert body["option_snapshot"]["actual_option_premium"] is None
    assert "NO VERIFIED OPTION DATA" in body["option_snapshot"]["message"]
    assert body["websocket_health"]["connected"] is False
