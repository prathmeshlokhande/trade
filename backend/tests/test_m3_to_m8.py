"""M3-M8 comprehensive tests: providers, 20 strategies, selectors, backtester, exits, optimizer, ML, Telegram, failure injection."""

from pathlib import Path
from types import SimpleNamespace
import numpy as np
import pandas as pd
import pytest

from backend.app.engines.backtester import (
    compare_champion_vs_challenger,
    detect_overfitting,
    monte_carlo_drawdown_simulation,
    run_option_bar_backtest,
    strategy_correlation_matrix,
    walk_forward_split,
)
from backend.app.engines.capital_growth import compute_drawdown_risk_factor, simulate_capital_growth
from backend.app.engines.data_providers import (
    AngelOneAdapter,
    CsvHistoricalAdapter,
    DataProviderUnavailableError,
    GrowwAdapter,
    RateLimiter,
    UpstoxAdapter,
    compute_reconnect_backoff,
    get_provider_comparison,
)
from backend.app.engines.exit_research import compare_exit_methods
from backend.app.engines.ml_research import run_chronological_ml_benchmarks
from backend.app.engines.option_selector import classify_moneyness, select_option_contract
from backend.app.engines.optimizer import cost_stress_test, grid_search_research, random_search_research
from backend.app.engines.strategies import build_all_strategies
from backend.app.engines.strategy_selector import select_best_decision
from backend.app.engines.telegram_notifier import format_trade_alert, send_telegram_message


def _make_df(n: int = 80, trend: float = 0.6) -> pd.DataFrame:
    closes = [24000.0 + i * trend * 5.0 + (4.0 if i % 4 == 0 else -2.0) for i in range(n)]
    return pd.DataFrame(
        {
            "open": [c - 3.0 for c in closes],
            "high": [c + 8.0 for c in closes],
            "low": [c - 8.0 for c in closes],
            "close": closes,
            "volume": [10000 + (i % 7) * 1500 for i in range(n)],
        }
    )


def test_m3_providers_refuse_silent_simulated_fallback(tmp_path: Path):
    for adapter in (AngelOneAdapter(), UpstoxAdapter(), GrowwAdapter()):
        with pytest.raises(DataProviderUnavailableError):
            adapter.fetch_historical_candles("NIFTY", "5m")
    assert len(get_provider_comparison()) == 5

    # Rate limiter & backoff
    rl = RateLimiter(2.0)
    assert rl.allow(10.0) and rl.allow(10.2) and not rl.allow(10.4) and rl.allow(11.1)
    assert compute_reconnect_backoff(0) == 1.0 and compute_reconnect_backoff(10, cap_seconds=30.0) == 30.0

    # CSV loader rejects malformed/duplicate/bad OHLC rows
    csv_file = tmp_path / "NIFTY_5m.csv"
    csv_file.write_text(
        "timestamp,open,high,low,close,volume\n"
        "1700000000,100,105,99,104,500\n"
        "1700000000,100,105,99,104,500\n"  # duplicate
        "1700000300,100,90,95,98,500\n"  # bad OHLC
        "1700000600,-10,5,1,2,100\n"  # negative price
        "1700000900,104,108,103,107,800\n",
        encoding="utf-8",
    )
    loaded = CsvHistoricalAdapter(str(tmp_path)).load_candles_from_csv(csv_file)
    assert loaded["accepted_rows"] == 2
    assert loaded["rejected_rows"] == 3
    assert loaded["is_live_data"] is False


def test_m4_all_20_strategies_execute_cleanly():
    df = _make_df(80)
    strategies = build_all_strategies()
    assert len(strategies) == 20
    ids = set()
    for s in strategies:
        sig = s.evaluate(df, {"vix": 13.5, "pcr_oi": 1.3, "ce_oi_change": 1000, "pe_oi_change": 5000, "htf_bias": "BULLISH"})
        assert sig.strategy_id not in ids
        ids.add(sig.strategy_id)
        assert sig.action in ("BUY CALL", "BUY PUT", "HOLD", "EXIT", "NO TRADE")
        assert 0.0 <= sig.score <= 1.0


def test_m4_strategy_selector_deduplicates_families_and_explains():
    res = select_best_decision(_make_df(80, trend=1.0), context={"vix": 13.0, "pcr_oi": 1.3})
    assert res["decision"] in ("BUY CALL", "BUY PUT", "NO TRADE")
    assert "explanation" in res and "rejected_alternatives" in res
    assert "NOT a probability" in res["score_note"]


def test_m4_option_selector_rejects_cheap_far_otm_lottery():
    assert classify_moneyness(24150, 24150, "CE", 50) == "ATM"
    assert classify_moneyness(24150, 24000, "CE", 50) == "ITM"
    assert classify_moneyness(24150, 24300, "CE", 50) == "OTM"

    rows = [
        {
            "strike": 25000,
            "ce": {"ltp": 5.0, "bid": 4.9, "ask": 5.1, "volume": 50000, "oi": 500000, "delta": 0.05, "iv": 18.0},
            "pe": {"ltp": 850.0, "bid": 845.0, "ask": 855.0, "volume": 500, "oi": 5000, "delta": -0.95, "iv": 18.0},
        },
        {
            "strike": 24150,
            "ce": {"ltp": 60.0, "bid": 59.75, "ask": 60.25, "volume": 50000, "oi": 250000, "delta": 0.50, "iv": 14.0},
            "pe": {"ltp": 58.0, "bid": 57.75, "ask": 58.25, "volume": 50000, "oi": 250000, "delta": -0.50, "iv": 14.0},
        },
    ]
    sel = select_option_contract(
        spot_price=24150,
        option_type="CE",
        rows=rows,
        lot_size=25,
        available_capital=25000.0,
        max_risk_inr=250.0,
        min_net_rr=1.2,
    )
    assert sel["decision"] == "CONTRACT_SELECTED"
    assert sel["selected"]["strike"] == 24150.0
    assert any(r["strike"] == 25000.0 and any("DELTA_OUT_OF_RANGE" in msg for msg in r["reasons"]) for r in sel["rejected_contracts"])


def test_m5_backtester_ambiguous_candle_wfa_mc_overfit_corr_champion():
    bars = [
        {"date": "2026-12-01", "open": 100, "high": 102, "low": 98, "close": 100},  # signal bar
        {"date": "2026-12-01", "open": 100, "high": 103, "low": 97, "close": 101},  # entry fill at open
        {"date": "2026-12-01", "open": 101, "high": 130, "low": 80, "close": 105},  # both SL & TP touched!
        {"date": "2026-12-02", "open": 100, "high": 125, "low": 99, "close": 120, "is_eod": True},
    ]
    res = run_option_bar_backtest(bars=bars, entry_indices=[0], lot_size=25, max_risk_inr=500.0, stop_loss_pct=0.08, target_pct=0.22, execution_delay_bars=1)
    assert res["ambiguous_candles"] == 1
    assert res["trades"][0]["exit_reason"] == "AMBIGUOUS_SL_FIRST"

    assert len(walk_forward_split(120, n_folds=3, train_ratio=0.7)) == 3
    mc = monte_carlo_drawdown_simulation([100, -50, 200, -80, 150], iterations=100)
    assert mc["iterations"] == 100 and mc["p95_max_drawdown_pct"] >= 0
    assert detect_overfitting(100.0, -10.0)["overfit_flag"] is True
    assert detect_overfitting(100.0, 80.0)["overfit_flag"] is False
    corr = strategy_correlation_matrix({"A": [1, 2, 3], "B": [2, 4, 6]})
    assert corr["A"]["B"] == 1.0
    cmp_res = compare_champion_vs_challenger({"total_trades": 40, "expectancy_per_trade": 10, "max_drawdown_pct": 5}, {"total_trades": 40, "expectancy_per_trade": 20, "max_drawdown_pct": 5})
    assert cmp_res["promote_recommended"] is True and cmp_res["auto_deploy"] is False


def test_m5_exit_research_optimizer_and_capital_growth():
    paths = [[100, 104, 109, 115, 125, 120], [100, 97, 91, 90, 95]]
    exits = compare_exit_methods(paths, lot_size=25)
    assert set(exits.keys()) == {"FIXED_RR", "PCT_TRAILING", "BREAKEVEN_THEN_TP", "TIME_EXIT", "PARTIAL_50_AT_1R"}

    bars = [{"open": 100, "high": 126, "low": 98, "close": 120} if i % 3 == 2 else {"open": 100, "high": 103, "low": 99, "close": 101} for i in range(15)]
    grid = grid_search_research(bars, [0, 3, 6], lot_size=25, sl_grid=[0.05, 0.08], tp_grid=[0.20, 0.25], max_risk_inr=500.0)
    assert grid["auto_deploy"] is False and len(grid["ranking"]) >= 1
    assert "ranking" in random_search_research(bars, [0, 3], lot_size=25)
    stress = cost_stress_test(bars, [0, 3], lot_size=25)
    assert len(stress) == 3 and stress[2]["total_charges"] >= stress[0]["total_charges"]

    assert compute_drawdown_risk_factor(25000, 25000)["risk_multiplier"] == 1.0
    assert compute_drawdown_risk_factor(23500, 25000)["risk_multiplier"] == 0.5
    assert compute_drawdown_risk_factor(22000, 25000)["status"] == "SUSPENDED"
    cg = simulate_capital_growth([200, -100, 300], 25000.0)
    assert cg["auto_scale_live_risk"] is False and cg["ending_capital"] == 25400.0


def test_m6_ml_research_chronological_baselines():
    rng = np.random.default_rng(42)
    X = rng.normal(size=(120, 4))
    y = (X[:, 0] + X[:, 1] > 0).astype(int)
    res = run_chronological_ml_benchmarks(X, y)
    assert res["status"] == "COMPLETED_OFFLINE"
    assert res["auto_deploy"] is False
    assert set(res["models"].keys()) == {"logistic_regression", "random_forest", "gradient_boosting"}
    assert sum(res["splits"].values()) == 120


def test_m7_telegram_notifier_dry_run_and_mocked_send():
    msg = format_trade_alert(
        event_type="PAPER_ENTRY",
        symbol="NIFTY",
        strike=24150,
        expiry="2026-12-24",
        quantity=25,
        entry_price=100.0,
        stop_loss=95.0,
        target=125.0,
        deployed_capital=2500.0,
        estimated_charges=65.0,
        net_rr=2.7,
    )
    assert "NIFTY 24150" in msg and "Net R:R" in msg
    assert send_telegram_message(msg, enabled=False)["status"] == "DRY_RUN_OR_NOT_CONFIGURED"

    class MockClient:
        def post(self, url, json):
            assert "sendMessage" in url and json["chat_id"] == "123"
            return SimpleNamespace(status_code=200)

    assert send_telegram_message(msg, bot_token="tok", chat_id="123", enabled=True, http_client=MockClient())["sent"] is True

    class FailingClient:
        def post(self, _url, json):
            raise TimeoutError("simulated timeout")

    fail = send_telegram_message(msg, bot_token="tok", chat_id="123", enabled=True, http_client=FailingClient())
    assert fail["sent"] is False and fail["status"] == "DELIVERY_FAILED"


def test_m8_new_api_routes(client):
    assert client.get("/api/v1/engines/providers").status_code == 200
    ev = client.get("/api/v1/engines/strategies/evaluate?symbol=NIFTY&timeframe=5m")
    assert ev.status_code == 200
    assert ev.json()["is_live_data"] is False
    assert ev.json()["data_source"] == "SIMULATED"
