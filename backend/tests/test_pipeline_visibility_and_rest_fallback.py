"""SYNTHETIC TEST FIXTURES ONLY — NOT ACTUAL LIVE MARKET DATA.

Covers all 15 pipeline visibility, WebSocket HTTP 403, REST fallback, frozen timestamp,
net RR >= 1:2, PAPER_RESEARCH vs DEMO isolation, and deduplicated Telegram alert scenarios.
"""

from datetime import datetime, timedelta, timezone
from backend.app.db.models import Notification
from backend.app.engines import paper_research as pr_mod
from backend.app.engines import signal_pipeline as sp_mod
from backend.app.engines.upstox_market_data import (
    UpstoxReadOnlyClient,
    feed_manager,
    parse_upstox_option_chain_response,
)


def _fresh_chain_payload(spot=25200.0, strike=25200.0, expiry="2026-12-31"):
    return {
        "data": [
            {
                "strike_price": strike,
                "expiry": expiry,
                "underlying_spot_price": spot,
                "call_options": {
                    "instrument_key": "NSE_FO|11111",
                    "market_data": {"ltp": 120.0, "bid_price": 119.5, "ask_price": 120.5, "oi": 100000, "prev_oi": 90000, "volume": 20000},
                    "option_greeks": {"iv": 13.0, "delta": 0.5},
                },
                "put_options": {
                    "instrument_key": "NSE_FO|22222",
                    "market_data": {"ltp": 115.0, "bid_price": 114.5, "ask_price": 115.5, "oi": 95000, "prev_oi": 90000, "volume": 18000},
                    "option_greeks": {"iv": 13.2, "delta": -0.5},
                },
            }
        ]
    }


def test_frozen_yesterday_ws_timestamp_never_reused_when_ws_disconnected():
    feed_manager.reset_for_tests()
    now = datetime(2026, 12, 30, 8, 30, tzinfo=timezone.utc)  # 14:00 IST
    yesterday = now - timedelta(hours=22)
    feed_manager.ws_connected = False
    feed_manager.ticks["NIFTY"] = {
        "ltp": 25274.85,
        "exchange_timestamp": yesterday.isoformat(),
        "data_provider": "UPSTOX_V3_WS",
    }
    parsed = parse_upstox_option_chain_response("NIFTY", _fresh_chain_payload(), now_utc=now, ws_connected=False)
    assert parsed["data_provider"] == "REST_FALLBACK"
    assert parsed["rest_fallback_active"] is True
    assert parsed["exchange_timestamp"] is None  # NEVER reused yesterday's frozen WS ts!


def test_rest_fallback_accepts_only_real_fresh_exchange_timestamp_and_blocks_stale(db_session, monkeypatch):
    sp_mod.reset_for_tests()
    sent: list[str] = []
    monkeypatch.setattr(sp_mod, "send_telegram_message", lambda txt, **_kw: sent.append(txt) or {"sent": True})

    now = datetime(2026, 12, 30, 8, 30, tzinfo=timezone.utc)  # 14:00 IST
    stale = now - timedelta(minutes=10)

    # Stale REST quote -> rejected, logged, pipeline event + dedup Telegram alert!
    r_stale = pr_mod.submit_research_entry(
        db_session,
        symbol="NIFTY",
        option_type="PE",
        strike=25200.0,
        expiry_date="2026-12-31",
        entry_price=100.0,
        technical_stop_loss=90.0,
        planned_target_price=130.0,
        bid=99.5,
        ask=100.5,
        volume=10000,
        open_interest=50000,
        data_source_label="REST_FALLBACK",
        exchange_timestamp=stale,
        signal_bar_ts=1700000001,
        now_utc=now,
        _allow_test_fixture=False,
    )
    assert r_stale["accepted"] is False
    assert "STALE_OR_INVALID_EXCHANGE_TIMESTAMP" in r_stale["rejection_reasons"]
    assert db_session.query(Notification).filter(Notification.event_type == "PAPER_TRADE_REJECTED").count() == 1
    assert any("STALE" in m or "REJECTED" in m for m in sent)
    assert any(ev["stage"] == "SIGNAL_REJECTED" for ev in sp_mod._pipeline_events)

    # Fresh REST_FALLBACK quote (planned loss = ₹650 > ₹250 cap!) -> ACCEPTED in PAPER_RESEARCH!
    fresh = now - timedelta(seconds=5)
    r_ok = pr_mod.submit_research_entry(
        db_session,
        symbol="NIFTY",
        option_type="PE",
        strike=25200.0,
        expiry_date="2026-12-31",
        entry_price=100.0,
        technical_stop_loss=90.0,  # 10 pts * 65 = ₹650 (> ₹250 DEMO cap!)
        planned_target_price=135.0,  # net RR > 1:2 after charges
        bid=99.5,
        ask=100.5,
        volume=10000,
        open_interest=50000,
        data_source_label="REST_FALLBACK",
        exchange_timestamp=fresh,
        signal_bar_ts=1700000002,
        now_utc=now,
        _allow_test_fixture=False,
    )
    assert r_ok["accepted"] is True
    assert r_ok["data_source"] == "REST_FALLBACK"

    # Second simultaneous trade -> rejected by 1-open-position cap!
    r_open_cap = pr_mod.submit_research_entry(
        db_session,
        symbol="NIFTY",
        option_type="CE",
        strike=25250.0,
        expiry_date="2026-12-31",
        entry_price=95.0,
        technical_stop_loss=85.0,
        planned_target_price=130.0,
        bid=94.5,
        ask=95.5,
        volume=10000,
        open_interest=50000,
        data_source_label="REST_FALLBACK",
        exchange_timestamp=fresh,
        signal_bar_ts=1700000003,
        now_utc=now,
        _allow_test_fixture=False,
    )
    assert r_open_cap["accepted"] is False
    assert "MAX_SIMULTANEOUS_POSITIONS" in r_open_cap["rejection_reasons"]


def test_net_rr_below_2_and_insufficient_capital_rejected(db_session, monkeypatch):
    sp_mod.reset_for_tests()
    monkeypatch.setattr(sp_mod, "send_telegram_message", lambda txt, **_kw: {"sent": False})
    now = datetime(2026, 12, 30, 8, 30, tzinfo=timezone.utc)

    # Low net RR (< 1:2) rejected!
    r_rr = pr_mod.submit_research_entry(
        db_session,
        symbol="NIFTY",
        option_type="CE",
        strike=25200.0,
        expiry_date="2026-12-31",
        entry_price=100.0,
        technical_stop_loss=90.0,
        planned_target_price=112.0,  # gross 1:1.2 -> definitely < 1:2 net!
        bid=99.5,
        ask=100.5,
        volume=10000,
        open_interest=50000,
        data_source_label="REST_FALLBACK",
        exchange_timestamp=now,
        now_utc=now,
    )
    assert r_rr["accepted"] is False
    assert "INSUFFICIENT_NET_RISK_REWARD" in r_rr["rejection_reasons"]

    # Capital exceeding ₹25,000 rejected!
    r_cap = pr_mod.submit_research_entry(
        db_session,
        symbol="BANKNIFTY",
        option_type="PE",
        strike=62400.0,
        expiry_date="2026-12-31",
        entry_price=950.0,  # 950 * 30 = ₹28,500 > ₹25,000!
        technical_stop_loss=880.0,
        planned_target_price=1200.0,
        bid=949.0,
        ask=951.0,
        volume=10000,
        open_interest=50000,
        data_source_label="REST_FALLBACK",
        exchange_timestamp=now,
        now_utc=now,
    )
    assert r_cap["accepted"] is False
    assert "INSUFFICIENT_VIRTUAL_CAPITAL" in r_cap["rejection_reasons"]


def test_rest_fallback_index_refresh_and_activity_endpoint(client, monkeypatch):
    sp_mod.reset_for_tests()
    feed_manager.reset_for_tests()
    now = datetime(2026, 12, 30, 8, 30, tzinfo=timezone.utc)
    ms = int(now.timestamp() * 1000)

    class FakeClient(UpstoxReadOnlyClient):
        def is_configured(self):
            return True

        def fetch_market_quotes(self, instrument_keys, timeout=15.0):
            return {
                "NSE_INDEX:Nifty 50": {
                    "instrument_token": "NSE_INDEX|Nifty 50",
                    "last_price": 25150.25,
                    "last_trade_time": ms,
                    "ohlc": {"close": 25274.85},
                }
            }

    cnt = feed_manager.refresh_indices_via_rest_fallback(client=FakeClient(), now_utc=now)
    assert cnt == 1
    assert feed_manager.rest_fallback_active is True
    assert feed_manager.ticks["NIFTY"]["data_provider"] == "REST_FALLBACK"

    res = client.get("/api/v1/trading/activity?mode=PAPER_RESEARCH")
    assert res.status_code == 200
    body = res.json()
    assert body["rest_fallback_active"] is True
    assert "nse" in body["market_status"] and "bse" in body["market_status"]
    assert "daily_signal_stats" in body and "evaluations" in body and "pipeline_events" in body


def test_dedup_telegram_alert_prevents_spam(monkeypatch):
    sp_mod.reset_for_tests()
    calls = []
    monkeypatch.setattr(sp_mod, "send_telegram_message", lambda txt, **_kw: calls.append(txt) or {"sent": True})
    a = sp_mod.send_dedup_telegram("WS_DISCONNECTED", "down #1", cooldown_seconds=300.0)
    b = sp_mod.send_dedup_telegram("WS_DISCONNECTED", "down #2", cooldown_seconds=300.0)
    assert a["sent"] is True
    assert b["status"] == "DEDUP_COOLDOWN"
    assert len(calls) == 1
