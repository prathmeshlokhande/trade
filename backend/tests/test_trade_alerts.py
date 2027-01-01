"""Unit tests verifying automatic BUY and SELL alerts (Dashboard + Telegram hook)."""

from datetime import datetime, timezone
from backend.app.db.models import Notification
from backend.app.engines import paper_research as pr_mod


def test_buy_and_sell_alerts_fire_on_entry_and_exit(client, db_session, monkeypatch):
    sent_messages: list[str] = []
    monkeypatch.setattr(
        pr_mod,
        "send_telegram_message",
        lambda text, **_kw: sent_messages.append(text) or {"sent": True, "status_code": 200},
    )

    now = datetime(2026, 12, 30, 5, 0, tzinfo=timezone.utc)  # 10:30 IST
    entry = pr_mod.submit_research_entry(
        db_session,
        symbol="NIFTY",
        option_type="CE",
        strike=25300.0,
        expiry_date="2026-12-31",
        entry_price=100.0,
        technical_stop_loss=90.0,
        bid=99.5,
        ask=100.5,
        volume=10000,
        open_interest=50000,
        strategy_code="EMA50_ENGULFING",
        data_source_label="UPSTOX_V2_REST",
        exchange_timestamp=now,
        now_utc=now,
        _allow_test_fixture=True,
    )
    assert entry["accepted"] is True
    assert len(sent_messages) == 1
    assert "PAPER_BUY" in sent_messages[0]
    assert "NIFTY" in sent_messages[0]

    buy_notif = db_session.query(Notification).filter(Notification.event_type == "PAPER_TRADE_BUY").first()
    assert buy_notif is not None
    assert "BUY" in buy_notif.title

    closed = pr_mod.tick_research_position(
        db_session,
        entry["position_id"],
        125.0,
        now_utc=datetime(2026, 12, 30, 9, 46, tzinfo=timezone.utc),  # 15:16 IST
    )
    assert closed["action"] == "CLOSED"
    assert len(sent_messages) == 2
    assert "PAPER_SELL" in sent_messages[1]
    assert "Balance:" in sent_messages[1]

    sell_notif = db_session.query(Notification).filter(Notification.event_type == "PAPER_TRADE_SELL").first()
    assert sell_notif is not None
    assert "SELL" in sell_notif.title
    assert "Net:" in sell_notif.message

    # Test alert endpoint works cleanly even when Telegram credentials are not set.
    test_res = client.post("/api/v1/integrations/notifications/test")
    assert test_res.status_code == 200
    assert test_res.json()["dashboard_recorded"] is True


def test_send_telegram_message_multiple_chat_ids_dedup_and_partial_failure():
    from types import SimpleNamespace
    from backend.app.engines.telegram_notifier import parse_telegram_chat_ids, send_telegram_message

    assert parse_telegram_chat_ids("111, 222;111\n333,") == ["111", "222", "333"]

    delivered_to: list[str] = []

    class FakeClient:
        def post(self, _url, json):
            delivered_to.append(json["chat_id"])
            if json["chat_id"] == "111":
                return SimpleNamespace(status_code=403)  # user hasn't tapped /start
            return SimpleNamespace(status_code=200)

    res = send_telegram_message(
        "Test multi-recipient alert",
        bot_token="dummy-token",
        chat_id="111, 222, 111",
        enabled=True,
        http_client=FakeClient(),
    )
    assert delivered_to == ["111", "222"]
    assert res["sent"] is True
    assert res["recipients_total"] == 2
    assert res["recipients_sent"] == 1
    assert res["recipients_failed"] == 1
