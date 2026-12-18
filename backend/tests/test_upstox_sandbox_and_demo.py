"""Comprehensive Upstox Sandbox & Demo Trading lifecycle tests (all 17 required scenarios).

Uses mocked httpx clients for external sandbox calls and isolated test fixtures tagged
TEST_FIXTURE so forced test trades are excluded from strategy profitability reports.
"""

from datetime import datetime, timezone
from types import SimpleNamespace
import httpx
import pytest

from backend.app.db.models import CapitalLedger, Instrument, Order, Position, Trade
from backend.app.engines.demo_orchestrator import execute_demo_order, get_demo_dashboard, tick_demo_position
from backend.app.engines.oms import can_retry_order
from backend.app.engines.upstox_sandbox import SandboxSecurityError, UpstoxSandboxClient


class FakeSandboxHttp:
    def __init__(self, status_code=200, body=None, exc=None):
        self.status_code = status_code
        self.body = body or {"status": "success", "data": {"order_id": "SB-ORD-101"}}
        self.exc = exc
        self.calls = []

    def request(self, method, url, headers=None, json=None, params=None):
        self.calls.append((method, url, json, params))
        if self.exc:
            raise self.exc
        return SimpleNamespace(status_code=self.status_code, json=lambda: self.body)


def test_sandbox_blocks_production_urls():
    for bad_url in ("https://api.upstox.com", "https://api-hft.upstox.com", "http://sandbox.upstox.com"):
        with pytest.raises(SandboxSecurityError):
            UpstoxSandboxClient(base_url=bad_url, access_token="tok")


def test_sandbox_unconfigured_does_not_fake_official_call():
    client = UpstoxSandboxClient(access_token="")
    assert client.connection_status()["status"] == "SANDBOX_CREDENTIALS_REQUIRED"
    res = client.place_order(instrument_token="NSE_FO|TEST", quantity=25, transaction_type="BUY", price=100.0)
    assert res.ok is False and res.status == "NOT_CONFIGURED"


def test_sandbox_place_modify_cancel_details_and_timeout_unknown():
    http = FakeSandboxHttp(200, {"data": {"order_id": "SB-999", "status": "open"}})
    sb = UpstoxSandboxClient(access_token="demo-tok", http_client=http)

    placed = sb.place_order(instrument_token="NSE_FO|123", quantity=25, transaction_type="BUY", price=100.0)
    assert placed.ok and placed.broker_order_id == "SB-999" and placed.execution_mode == "SANDBOX_EXECUTION"

    modified = sb.modify_order(order_id="SB-999", quantity=25, price=101.0)
    assert modified.ok and modified.status == "MODIFIED"

    details = sb.get_order_details("SB-999")
    assert details.ok and details.status == "OPEN"

    cancelled = sb.cancel_order("SB-999")
    assert cancelled.ok and cancelled.status == "CANCELLED"

    # Rejection
    rej_sb = UpstoxSandboxClient(access_token="demo-tok", http_client=FakeSandboxHttp(400, {"message": "Insufficient margin"}))
    rejected = rej_sb.place_order(instrument_token="NSE_FO|123", quantity=25, transaction_type="BUY", price=100.0)
    assert not rejected.ok and rejected.status == "REJECTED"

    # Timeout -> UNKNOWN -> NEVER blindly retry
    to_sb = UpstoxSandboxClient(access_token="demo-tok", http_client=FakeSandboxHttp(exc=httpx.ReadTimeout("timeout")))
    unknown = to_sb.place_order(instrument_token="NSE_FO|123", quantity=25, transaction_type="BUY", price=100.0)
    assert not unknown.ok and unknown.status == "UNKNOWN" and unknown.can_retry is False
    assert can_retry_order("UNKNOWN") is False


def test_demo_full_lifecycle_call_put_tp_sl_trail_eod_guards_and_exclusion(db_session):
    inst = db_session.query(Instrument).filter(Instrument.symbol == "NIFTY").first()
    inst.lot_size = 25
    db_session.commit()

    sb = UpstoxSandboxClient(access_token="demo-tok", http_client=FakeSandboxHttp(200, {"data": {"order_id": "SB-001"}}))
    morning = datetime(2026, 12, 18, 4, 30, 0, tzinfo=timezone.utc)  # 10:00 IST
    eod = datetime(2026, 12, 18, 9, 46, 0, tzinfo=timezone.utc)  # 15:16 IST

    # 1. Automatic CALL entry + duplicate order prevention
    e1 = execute_demo_order(
        db_session, symbol="NIFTY", option_type="CE", strike=24150, expiry_date="2026-12-24",
        entry_price=100.0, stop_loss_price=95.0, target_price=125.0, bid=99.75, ask=100.25,
        idempotency_key="DEMO-KEY-1", is_test_fixture=True, sandbox_client=sb, now_utc=morning,
    )
    assert e1["accepted"] is True and e1["execution_backend"] == "SANDBOX_EXECUTION"

    dup = execute_demo_order(
        db_session, symbol="NIFTY", option_type="CE", strike=24150, expiry_date="2026-12-24",
        entry_price=100.0, stop_loss_price=95.0, target_price=125.0, bid=99.75, ask=100.25,
        idempotency_key="DEMO-KEY-1", is_test_fixture=True, sandbox_client=sb, now_utc=morning,
    )
    assert dup["accepted"] is True and dup["duplicate"] is True

    # 2. Trailing SL at +1R -> Target hit
    tr = tick_demo_position(db_session, e1["position_id"], 108.0, is_test_fixture=True, now_utc=morning)
    assert tr["action"] == "TRAILING_UPDATED" and tr["trailing_stop"] == 103.0
    tp = tick_demo_position(db_session, e1["position_id"], 126.0, is_test_fixture=True, now_utc=morning)
    assert tp["action"] == "CLOSED" and tp["exit_reason"] == "TARGET_HIT"

    # 3. Automatic PUT entry -> EOD close
    e2 = execute_demo_order(
        db_session, symbol="NIFTY", option_type="PE", strike=24100, expiry_date="2026-12-24",
        entry_price=100.0, stop_loss_price=95.0, target_price=125.0, bid=99.75, ask=100.25,
        idempotency_key="DEMO-KEY-2", is_test_fixture=True, sandbox_client=sb, now_utc=morning,
    )
    assert e2["accepted"] is True
    eod_exit = tick_demo_position(db_session, e2["position_id"], 101.0, is_test_fixture=True, now_utc=eod)
    assert eod_exit["action"] == "CLOSED" and eod_exit["exit_reason"] == "EOD_SQUAREOFF"

    # 4. Forced TEST_FIXTURE trades MUST be excluded from strategy profitability report!
    dash = get_demo_dashboard(db_session, sandbox_client=sb)
    assert dash["account"]["total_trades"] == 0
    assert dash["strategy_performance"] == {}
    assert dash["real_money_trading"] is False

    # 5. API disconnect / unknown status handling
    to_sb = UpstoxSandboxClient(access_token="demo-tok", http_client=FakeSandboxHttp(exc=httpx.ConnectError("offline")))
    e3 = execute_demo_order(
        db_session, symbol="NIFTY", option_type="CE", strike=24200, expiry_date="2026-12-24",
        entry_price=100.0, stop_loss_price=95.0, target_price=125.0, bid=99.75, ask=100.25,
        idempotency_key="DEMO-KEY-3", sandbox_client=to_sb, now_utc=morning,
    )
    assert not e3["accepted"] and e3["status"] == "UNKNOWN" and e3["can_retry"] is False
    assert db_session.query(Order).filter(Order.status == "UNKNOWN").count() == 1


def test_demo_api_routes_and_kill_switch_and_insufficient_balance(client, db_session):
    dash = client.get("/api/v1/demo/dashboard")
    assert dash.status_code == 200
    assert dash.json()["real_money_trading"] is False
    assert dash.json()["account"]["starting_balance"] == 25000.0
    assert len(dash.json()["provider_evaluation"]) == 4

    # Activate kill switch -> demo order MUST be blocked
    client.post("/api/v1/system/kill-switch/activate", json={"reason": "Demo safety test"})
    blocked = client.post(
        "/api/v1/demo/orders/execute",
        json={
            "symbol": "NIFTY", "option_type": "CE", "strike": 24150, "expiry_date": "2026-12-24",
            "entry_price": 100.0, "stop_loss_price": 95.0, "target_price": 125.0, "bid": 99.75, "ask": 100.25,
        },
    )
    assert blocked.status_code == 422
    assert "KILL_SWITCH_ACTIVE" in blocked.json()["detail"]["rejection_reasons"]
    client.post("/api/v1/system/kill-switch/reset", json={"reason": "Done"})

    # Insufficient balance guard
    db_session.add(CapitalLedger(entry_type="WITHDRAWAL", amount=-24900.0, balance_after=100.0, mode="DEMO", description="Drain test", verification_status="TEST_FIXTURE"))
    db_session.commit()
    low_bal = execute_demo_order(
        db_session, symbol="NIFTY", option_type="CE", strike=24150, expiry_date="2026-12-24",
        entry_price=100.0, stop_loss_price=95.0, target_price=125.0, bid=99.75, ask=100.25,
    )
    assert not low_bal["accepted"] and "RISK_BUDGET_OR_CAPITAL_EXCEEDED" in low_bal["rejection_reasons"]
