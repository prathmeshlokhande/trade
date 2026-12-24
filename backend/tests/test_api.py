"""REST API, security, simulated data labeling, and live-trading lock tests."""


def test_health_defaults_to_paper_and_live_disabled(client):
    res = client.get("/api/v1/system/health")
    assert res.status_code == 200
    data = res.json()
    assert data["mode"] == "PAPER"
    assert data["live_trading_enabled"] is False
    assert data["data_source"] in ("DATA UNAVAILABLE", "DISCONNECTED", "DELAYED", "STALE", "VERIFIED LIVE")
    assert data["is_live_data"] is False


def test_overview_returns_12_kpis_without_fabricated_metrics(client):
    res = client.get("/api/v1/system/overview")
    assert res.status_code == 200
    cards = res.json()["cards"]
    assert cards["current_capital"] == 25000.0
    assert cards["total_trades"] == 0
    assert cards["win_rate_pct"] is None
    assert cards["profit_factor"] is None
    assert cards["max_drawdown_pct"] is None
    assert cards["operating_mode"] == "PAPER_RESEARCH"
    assert cards["data_freshness"]["is_live_data"] is False

    paper_cards = client.get("/api/v1/system/overview?mode=PAPER").json()["cards"]
    assert paper_cards["operating_mode"] == "PAPER"


def test_live_trading_activation_blocked_with_403(client):
    res = client.post("/api/v1/system/mode/request", json={"target_mode": "LIVE", "reason": "test"})
    assert res.status_code == 403
    detail = res.json()["detail"]
    assert detail["live_readiness"]["locked"] is True

    # Verify audit trail logged blocked attempt
    audits = client.get("/api/v1/system/audit-logs").json()["items"]
    assert any(a["action"] == "LIVE_MODE_DENIED" and a["status"] == "BLOCKED" for a in audits)


def test_protected_settings_cannot_be_overwritten(client):
    res = client.put("/api/v1/system/settings/trading_mode", json={"value": "LIVE"})
    assert res.status_code == 403


def test_market_endpoints_never_serve_fake_simulated_prices(client):
    watch = client.get("/api/v1/market/watch").json()
    assert watch["status"] in ("DATA UNAVAILABLE", "DISCONNECTED")
    assert watch["is_live_data"] is False
    assert len(watch["items"]) == 4
    for item in watch["items"]:
        assert item["ltp"] is None
        assert item["status"] in ("DATA UNAVAILABLE", "DISCONNECTED")

    candles = client.get("/api/v1/market/candles?symbol=NIFTY&timeframe=5m&limit=40").json()
    assert candles["status"] in ("DATA UNAVAILABLE", "DISCONNECTED")
    assert candles["is_live_data"] is False
    assert candles["candles"] == []

    chain = client.get("/api/v1/market/option-chain?symbol=NIFTY").json()
    assert chain["status"] in ("DATA UNAVAILABLE", "DISCONNECTED")
    assert chain["is_live_data"] is False
    assert chain["rows"] == []
    assert "NO VERIFIED OPTION DATA" in chain["disclaimer"]


def test_broker_endpoint_never_exposes_secrets(client):
    res = client.get("/api/v1/integrations/brokers")
    assert res.status_code == 200
    body_text = res.text.lower()
    assert "api_secret_value" not in body_text
    assert "totp_secret" not in body_text
    items = res.json()["items"]
    assert len(items) == 5
    for item in items:
        assert "has_api_key" in item
        assert "has_api_secret" in item


def test_strategy_registry_has_sole_ema50_engulfing_strategy(client):
    res = client.get("/api/v1/strategies")
    assert res.status_code == 200
    items = res.json()["items"]
    assert len(items) == 1
    assert items[0]["code"] == "EMA50_ENGULFING"
    assert items[0]["name"] == "50 EMA Pullback + Engulfing"
    assert items[0]["is_enabled"] is True
    assert items[0]["is_implemented"] is True

    patch_res = client.patch("/api/v1/strategies/EMA50_ENGULFING", json={"is_enabled": True})
    assert patch_res.status_code == 200
    assert patch_res.json()["is_enabled"] is True
    assert patch_res.json()["is_implemented"] is True


def test_kill_switch_activate_and_reset_flow(client):
    act = client.post("/api/v1/system/kill-switch/activate", json={"reason": "QA safety drill"})
    assert act.status_code == 200
    assert act.json()["kill_switch_active"] is True

    health = client.get("/api/v1/system/health").json()
    assert health["mode"] == "HALTED"

    rst = client.post("/api/v1/system/kill-switch/reset", json={"reason": "Drill complete"})
    assert rst.status_code == 200
    assert rst.json()["kill_switch_active"] is False

    health_after = client.get("/api/v1/system/health").json()
    assert health_after["mode"] == "PAPER"
