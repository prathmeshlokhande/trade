"""Tests for default PAPER_RESEARCH mode, strict ledger isolation, 20-field live open-trade
telemetry, real-time P&L reconciliation, database migration 003, and backup/restore round-trip.
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import sessionmaker

from backend.app.db.backup import create_ledger_backup, restore_ledger_backup
from backend.app.db.migrations import run_migrations
from backend.app.db.models import CapitalLedger, Instrument, Position, Trade
from backend.app.db.seed import seed_database
from backend.app.db.session import Base, _normalize_database_url
from backend.app.engines.paper_research import submit_research_entry, tick_research_position


REQUIRED_OPEN_TRADE_FIELDS = {
    "id",
    "trade_number",
    "entry_ts",
    "strategy_code",
    "symbol",
    "option_type",
    "strike",
    "expiry_date",
    "lot_size",
    "quantity",
    "lots",
    "entry_price",
    "current_price",
    "stop_loss",
    "target_price",
    "trailing_stop",
    "deployed_capital",
    "estimated_charges",
    "unrealized_gross_pnl",
    "estimated_net_pnl",
    "status",
    "data_source",
}


def test_default_overview_is_paper_research_without_paper_limits(client):
    resp = client.get("/api/v1/system/overview")
    assert resp.status_code == 200
    data = resp.json()
    assert data["selected_mode"] == "PAPER_RESEARCH"
    assert data["cards"]["starting_capital"] == 25000.0
    assert data["risk_config"]["max_risk_per_trade_inr"] is None
    assert data["risk_config"]["max_daily_loss_inr"] is None
    assert data["risk_config"]["max_trades_per_day"] is None
    assert data["risk_config"]["signal_based_unlimited"] is True
    assert data["risk_config"]["max_simultaneous_positions"] == 1
    assert data["risk_config"]["intraday_squareoff_time_ist"] == "15:15"


def test_live_open_trade_20_fields_mtm_updates_and_close_reconciliation(client, db_session):
    now = datetime(2026, 12, 28, 4, 30, tzinfo=timezone.utc)  # 10:00 IST (market open)
    entry = submit_research_entry(
        db_session,
        symbol="NIFTY",
        option_type="CE",
        strike=25300.0,
        expiry_date="2026-12-29",
        entry_price=100.0,
        technical_stop_loss=90.0,
        bid=99.5,
        ask=100.5,
        volume=5000,
        open_interest=50000,
        strategy_code="EMA50_ENGULFING",
        data_source_label="UPSTOX_V2_REST",
        exchange_timestamp=now,
        now_utc=now,
        _allow_test_fixture=True,
    )
    assert entry["accepted"] is True
    pos_id = entry["position_id"]

    # 1. Open trade must be immediately visible before market close with all 20+ fields.
    lp1 = client.get("/api/v1/trading/live-paper?mode=PAPER_RESEARCH").json()
    assert len(lp1["open_trades"]) == 1
    ot1 = lp1["open_trades"][0]
    assert REQUIRED_OPEN_TRADE_FIELDS.issubset(ot1.keys())
    assert ot1["strategy_code"] == "EMA50_ENGULFING"
    assert ot1["option_type"] == "CE"
    assert ot1["target_price"] is None
    assert ot1["target_mode"] == "DYNAMIC_TRAILING"
    assert ot1["status"] == "OPEN"
    assert ot1["unrealized_gross_pnl"] == 0.0
    assert lp1["summary"]["open_positions"] == 1
    assert lp1["summary"]["reconciliation_ok"] is True

    # 2. Price ticks higher -> unrealized gross, estimated net, and trailing SL update live!
    tick_research_position(
        db_session,
        pos_id,
        125.0,
        atr_option=6.0,
        exit_method="HYBRID_TRAILING",
        now_utc=now + timedelta(minutes=5),
    )
    lp2 = client.get("/api/v1/trading/live-paper?mode=PAPER_RESEARCH").json()
    ot2 = lp2["open_trades"][0]
    assert ot2["current_price"] == 125.0
    assert ot2["unrealized_gross_pnl"] == round(25.0 * ot2["quantity"], 2)
    assert ot2["estimated_net_pnl"] < ot2["unrealized_gross_pnl"]  # charges deducted!
    assert ot2["estimated_charges"] > 0
    assert ot2["trailing_stop"] >= ot1["stop_loss"]
    assert lp2["summary"]["unrealized_pnl"] == ot2["estimated_net_pnl"]
    assert lp2["summary"]["realized_pnl"] == 0.0

    # Strict mode isolation: PAPER and DEMO must NOT see this open trade!
    assert len(client.get("/api/v1/trading/live-paper?mode=PAPER").json()["open_trades"]) == 0
    assert len(client.get("/api/v1/trading/live-paper?mode=DEMO").json()["open_trades"]) == 0

    # 3. EOD exit closes position -> immediately visible in recently_closed & all_trades, ledger reconciled!
    close_res = tick_research_position(
        db_session,
        pos_id,
        120.0,
        exit_method="HYBRID_TRAILING",
        now_utc=datetime(2026, 12, 28, 9, 46, tzinfo=timezone.utc),  # 15:16 IST
    )
    assert close_res["action"] == "CLOSED"

    lp3 = client.get("/api/v1/trading/live-paper?mode=PAPER_RESEARCH").json()
    assert lp3["summary"]["open_positions"] == 0
    assert lp3["summary"]["closed_positions"] == 1
    assert len(lp3["recently_closed"]) == 1
    assert len(lp3["all_trades"]) == 1
    assert lp3["all_trades"][0]["strategy_code"] == "EMA50_ENGULFING"
    assert lp3["summary"]["realized_pnl"] == close_res["net_pnl"]
    assert lp3["summary"]["total_charges"] == close_res["charges"]
    assert lp3["summary"]["current_capital"] == round(25000.0 + close_res["net_pnl"], 2)
    assert lp3["summary"]["reconciliation_ok"] is True


def test_database_url_normalization_and_migration_idempotency(tmp_path: Path):
    assert _normalize_database_url("postgres://u:p@ep-abc.neon.tech/neondb") == "postgresql+psycopg://u:p@ep-abc.neon.tech/neondb?sslmode=require"
    assert _normalize_database_url("postgresql://u:p@h.supabase.co/db") == "postgresql+psycopg://u:p@h.supabase.co/db?sslmode=require"
    assert _normalize_database_url("postgresql://u:p@h.aivencloud.com/db?sslmode=verify-full") == "postgresql+psycopg://u:p@h.aivencloud.com/db?sslmode=verify-full"
    assert _normalize_database_url("postgresql://u:p@localhost:5432/db") == "postgresql+psycopg://u:p@localhost:5432/db"
    assert _normalize_database_url("sqlite:///data/test.db") == "sqlite:///data/test.db"

    db_file = tmp_path / "mig_test.db"
    eng = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=eng)
    run_migrations(eng)
    run_migrations(eng)  # second run must be completely idempotent
    cols = {c["name"] for c in inspect(eng).get_columns("positions")}
    assert {"strategy_code", "lot_size", "verification_status"}.issubset(cols)
    eng.dispose()


def test_backup_and_idempotent_restore_round_trip(tmp_path: Path):
    backup_dir = tmp_path / "backups"
    src_eng = create_engine(f"sqlite:///{tmp_path / 'src.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=src_eng)
    run_migrations(src_eng)
    SrcSession = sessionmaker(bind=src_eng)
    src_db = SrcSession()
    seed_database(src_db)
    inst = src_db.query(Instrument).filter(Instrument.symbol == "NIFTY").first()
    now = datetime(2026, 12, 24, 6, 0, tzinfo=timezone.utc)
    for idx, mode in enumerate(("PAPER_RESEARCH", "PAPER", "DEMO")):
        src_db.add(
            CapitalLedger(
                entry_type="REALIZED_PNL",
                amount=100.0 * (idx + 1),
                balance_after=25000.0 + 100.0 * (idx + 1),
                mode=mode,
                reference_id=f"BK-TEST-{mode}",
                description=f"Backup round-trip {mode}",
                verification_status="UPSTOX_V2_REST",
                created_at=now,
            )
        )
        src_db.add(
            Trade(
                instrument_id=inst.id,
                mode=mode,
                strategy_code="EMA50_ENGULFING",
                trading_symbol="NIFTY 2026-12-29 25300 CE",
                option_type="CE",
                strike=25300.0,
                expiry_date="2026-12-29",
                quantity=65,
                entry_price=100.0,
                exit_price=105.0,
                gross_pnl=325.0,
                total_charges=50.0,
                net_pnl=275.0,
                exit_reason="TRAILING_STOP",
                verification_status="UPSTOX_V2_REST",
                entry_ts=now,
                exit_ts=now + timedelta(minutes=10),
            )
        )
    src_db.commit()
    info = create_ledger_backup(src_db, backup_dir=backup_dir)
    assert info["counts"]["trades"] == 3
    src_db.close()
    src_eng.dispose()

    # Restore into a fresh DB (simulating container/redeploy recovery)
    dst_eng = create_engine(f"sqlite:///{tmp_path / 'dst.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=dst_eng)
    run_migrations(dst_eng)
    DstSession = sessionmaker(bind=dst_eng)
    dst_db = DstSession()
    seed_database(dst_db)
    r1 = restore_ledger_backup(dst_db, info["path"])
    assert r1["restored"]["trades"] == 3
    assert dst_db.query(Trade).count() == 3

    # Restoring twice must be idempotent (zero duplicate rows!)
    r2 = restore_ledger_backup(dst_db, info["path"])
    assert r2["restored"]["trades"] == 0
    assert all(v == 0 for v in r2["restored"].values())
    assert dst_db.query(Trade).count() == 3
    dst_db.close()
    dst_eng.dispose()


def test_v2_backup_preserves_operational_tables_idempotently(tmp_path: Path):
    from backend.app.db.models import AuditLog, Notification, RiskEvent, Signal, SystemLog

    src_eng = create_engine(f"sqlite:///{tmp_path / 'op_src.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=src_eng)
    run_migrations(src_eng)
    SrcS = sessionmaker(bind=src_eng)
    sdb = SrcS()
    seed_database(sdb)
    inst = sdb.query(Instrument).filter(Instrument.symbol == "NIFTY").first()
    now = datetime(2026, 12, 30, 8, 30, tzinfo=timezone.utc)
    sdb.add(Signal(instrument_id=inst.id, action="BUY PUT", option_symbol="NIFTY 25050 PE", strike=25050.0, option_type="PE", expiry_date="2026-12-31", rejection_reason="TEST", data_source="REST_FALLBACK", verification_status="REST_FALLBACK", created_at=now))
    sdb.add(RiskEvent(event_type="DEMO_ENTRY_REJECTED", severity="WARN", message="Test rejection", created_at=now))
    sdb.add(Notification(channel="DASHBOARD", event_type="PAPER_TRADE_REJECTED", title="REJ NIFTY", message="msg", created_at=now))
    sdb.add(AuditLog(actor="system", action="TEST_OP", resource="db", status="OK", created_at=now))
    sdb.add(SystemLog(level="WARN", module="paper_research", message="REJECTED test", created_at=now))
    sdb.commit()
    info = create_ledger_backup(sdb, backup_dir=tmp_path / "bk")
    assert info["counts"]["signals"] == 1
    assert info["counts"]["risk_events"] == 1
    assert info["counts"]["notifications"] >= 1
    assert info["counts"]["audit_logs"] >= 1
    assert info["counts"]["system_logs"] >= 1
    sdb.close()
    src_eng.dispose()

    dst_eng = create_engine(f"sqlite:///{tmp_path / 'op_dst.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=dst_eng)
    run_migrations(dst_eng)
    DstS = sessionmaker(bind=dst_eng)
    ddb = DstS()
    seed_database(ddb)
    r1 = restore_ledger_backup(ddb, info["path"])
    assert r1["restored"]["signals"] == 1
    assert r1["restored"]["risk_events"] == 1
    r2 = restore_ledger_backup(ddb, info["path"])
    assert all(v == 0 for v in r2["restored"].values())
    ddb.close()
    dst_eng.dispose()


def test_backup_api_rejects_path_traversal(client):
    res = client.post("/api/v1/system/backups/restore", json={"file": "../../.env"})
    assert res.status_code == 400
    assert client.get("/api/v1/system/backups").status_code == 200
