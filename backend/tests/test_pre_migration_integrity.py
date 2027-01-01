"""Regression tests for pre-migration integrity fixes:
- Backup v2.0 foreign-key preservation & safe rollback (Signal.strategy_id, Order.signal_id, Trade.order_id, AuditLog.user_id)
- No silent instrument fallback
- Intra-file deduplication
- Same-second distinct events & microsecond timestamp precision
- Repeated idempotent restore
- Durable SignalEvaluation & SignalPipelineEvent persistence across cache resets / restarts
- Analytics capital-ledger mode isolation (PAPER_RESEARCH, PAPER, DEMO)
- migrate_to_postgres temp-file cleanup on success and failure
"""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.db.backup import create_ledger_backup, restore_ledger_backup
from backend.app.db.migrations import run_migrations
from backend.app.db.models import (
    AuditLog,
    CapitalLedger,
    Instrument,
    Notification,
    Order,
    RiskEvent,
    Signal,
    SignalEvaluation,
    SignalPipelineEvent,
    Strategy,
    SystemLog,
    Trade,
    User,
)
from backend.app.db.seed import seed_database
from backend.app.db.session import Base
from backend.app.engines import signal_pipeline as sp_mod
from scripts import migrate_to_postgres as mtp_mod


def _make_seeded_db(db_path: Path):
    eng = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=eng)
    run_migrations(eng)
    Session = sessionmaker(bind=eng)
    db = Session()
    seed_database(db)
    return eng, db


def test_backup_v2_preserves_all_four_foreign_keys_across_remapped_ids(tmp_path: Path):
    src_eng, sdb = _make_seeded_db(tmp_path / "fk_src.db")
    inst = sdb.query(Instrument).filter(Instrument.symbol == "NIFTY").first()
    strat = sdb.query(Strategy).filter(Strategy.code == "EMA50_ENGULFING").first()
    user = User(username="auditor_src", email="auditor@example.com", password_hash="x", role="admin")
    sdb.add(user)
    sdb.flush()

    now = datetime(2026, 12, 30, 5, 15, 30, 123456, tzinfo=timezone.utc)
    sig = Signal(
        instrument_id=inst.id,
        strategy_id=strat.id,
        action="BUY CALL",
        option_symbol="NIFTY 2026-12-31 25200 CE",
        strike=25200.0,
        option_type="CE",
        expiry_date="2026-12-31",
        signal_score=0.85,
        justification="EMA50 pullback + bullish engulfing",
        data_source="REST_FALLBACK",
        verification_status="REST_FALLBACK",
        created_at=now,
    )
    sdb.add(sig)
    sdb.flush()

    order = Order(
        idempotency_key="FK-ORD-001",
        instrument_id=inst.id,
        signal_id=sig.id,
        mode="PAPER_RESEARCH",
        trading_symbol="NIFTY 2026-12-31 25200 CE",
        side="BUY",
        order_type="LIMIT",
        quantity=65,
        lot_size=65,
        price=100.0,
        stop_loss=90.0,
        target_price=130.0,
        status="FILLED",
        data_source="REST_FALLBACK",
        created_at=now + timedelta(microseconds=250),
    )
    sdb.add(order)
    sdb.flush()

    trade = Trade(
        instrument_id=inst.id,
        order_id=order.id,
        mode="PAPER_RESEARCH",
        strategy_code="EMA50_ENGULFING",
        trading_symbol="NIFTY 2026-12-31 25200 CE",
        option_type="CE",
        strike=25200.0,
        expiry_date="2026-12-31",
        quantity=65,
        entry_price=100.0,
        exit_price=120.0,
        gross_pnl=1300.0,
        total_charges=110.0,
        net_pnl=1190.0,
        exit_reason="TRAILING_STOP",
        verification_status="REST_FALLBACK",
        entry_ts=now + timedelta(microseconds=500),
        exit_ts=now + timedelta(minutes=5, microseconds=654321),
    )
    sdb.add(trade)
    sdb.flush()

    audit = AuditLog(
        user_id=user.id,
        actor="auditor_src",
        action="FK_CHECK",
        resource="orders",
        status="OK",
        details_json='{"check": true}',
        created_at=now + timedelta(microseconds=999),
    )
    sdb.add(audit)
    sdb.commit()

    info = create_ledger_backup(sdb, backup_dir=tmp_path / "bk")
    sdb.close()
    src_eng.dispose()

    # Destination DB where user/signal/order get DIFFERENT autoincrement IDs!
    dst_eng, ddb = _make_seeded_db(tmp_path / "fk_dst.db")
    # Insert decoy rows to force different autoincrement IDs in destination DB
    ddb.add(User(username="decoy1", email="d1@example.com", password_hash="x", role="viewer"))
    ddb.add(User(username="decoy2", email="d2@example.com", password_hash="x", role="viewer"))
    dst_user = User(username="auditor_src", email="auditor@example.com", password_hash="x", role="admin")
    ddb.add(dst_user)
    dst_inst = ddb.query(Instrument).filter(Instrument.symbol == "NIFTY").first()
    ddb.add(Signal(instrument_id=dst_inst.id, action="NO TRADE", option_symbol="DECOY", created_at=now - timedelta(days=1)))
    ddb.flush()
    ddb.add(Order(idempotency_key="DECOY-ORD", instrument_id=dst_inst.id, mode="PAPER", trading_symbol="DECOY", side="BUY", quantity=65, lot_size=65, price=1.0, status="CANCELLED"))
    ddb.commit()

    r1 = restore_ledger_backup(ddb, info["path"])
    assert r1["restored"]["signals"] == 1
    assert r1["restored"]["orders"] == 1
    assert r1["restored"]["trades"] == 1
    assert r1["restored"]["audit_logs"] >= 1

    r_sig = ddb.query(Signal).filter(Signal.option_symbol == "NIFTY 2026-12-31 25200 CE").first()
    r_ord = ddb.query(Order).filter(Order.idempotency_key == "FK-ORD-001").first()
    r_trd = ddb.query(Trade).filter(Trade.trading_symbol == "NIFTY 2026-12-31 25200 CE").first()
    r_aud = ddb.query(AuditLog).filter(AuditLog.action == "FK_CHECK").first()
    dst_strat = ddb.query(Strategy).filter(Strategy.code == "EMA50_ENGULFING").first()

    # Verify ALL 4 FKs point to the exact remapped destination rows (NOT NULL, NOT wrong ID!)
    assert r_sig.strategy_id == dst_strat.id
    assert r_ord.signal_id == r_sig.id
    assert r_trd.order_id == r_ord.id
    assert r_aud.user_id == dst_user.id and dst_user.id != user.id

    # Verify microsecond timestamp precision preserved!
    assert r_sig.created_at.microsecond == 123456
    assert r_trd.exit_ts.microsecond == 777777  # 123456 + 654321 exact microsecond precision preserved

    # Second restore must be strictly idempotent (zero duplicates!)
    r2 = restore_ledger_backup(ddb, info["path"])
    assert all(v == 0 for v in r2["restored"].values())

    ddb.close()
    dst_eng.dispose()


def test_restore_fails_safely_on_missing_fk_or_instrument(tmp_path: Path):
    dst_eng, ddb = _make_seeded_db(tmp_path / "fail_dst.db")
    base_ts = "2026-12-30T05:00:00.123456+00:00"

    bad_cases = [
        ("missing_instrument", {
            "trades": [{"source_id": 1, "symbol": "FAKEINDEX", "mode": "PAPER_RESEARCH", "strategy_code": "EMA50_ENGULFING", "trading_symbol": "FAKE 100 CE", "option_type": "CE", "strike": 100.0, "expiry_date": "2026-12-31", "quantity": 1, "entry_price": 10.0, "exit_price": 12.0, "gross_pnl": 2.0, "total_charges": 0.5, "net_pnl": 1.5, "exit_reason": "SL", "verification_status": "REST_FALLBACK", "entry_ts": base_ts, "exit_ts": base_ts}],
        }, "FAKEINDEX"),
        ("missing_strategy_fk", {
            "signals": [{"source_id": 1, "symbol": "NIFTY", "strategy_id": 999, "strategy_code": "MISSING_STRAT", "action": "BUY CALL", "option_symbol": "NIFTY CE", "created_at": base_ts}],
        }, "MISSING_STRAT"),
        ("missing_signal_fk", {
            "orders": [{"source_id": 1, "idempotency_key": "BAD-ORD", "symbol": "NIFTY", "signal_id": 999, "mode": "PAPER_RESEARCH", "trading_symbol": "NIFTY CE", "side": "BUY", "quantity": 65, "lot_size": 65, "price": 100.0, "status": "FILLED", "created_at": base_ts}],
        }, "BAD-ORD"),
        ("missing_order_fk", {
            "trades": [{"source_id": 1, "symbol": "NIFTY", "order_id": 999, "order_idempotency_key": "NO-SUCH-ORD", "mode": "PAPER_RESEARCH", "strategy_code": "EMA50_ENGULFING", "trading_symbol": "NIFTY CE", "option_type": "CE", "strike": 25200.0, "expiry_date": "2026-12-31", "quantity": 65, "entry_price": 100.0, "exit_price": 105.0, "gross_pnl": 325.0, "total_charges": 50.0, "net_pnl": 275.0, "exit_reason": "SL", "verification_status": "REST_FALLBACK", "entry_ts": base_ts, "exit_ts": base_ts}],
        }, "NO-SUCH-ORD"),
        ("missing_user_fk", {
            "audit_logs": [{"source_id": 1, "user_id": 999, "username": "ghost_user", "actor": "ghost_user", "action": "EDIT", "resource": "cfg", "status": "OK", "created_at": base_ts}],
        }, "ghost_user"),
    ]

    for name, payload, expected_hint in bad_cases:
        p = tmp_path / f"{name}.json"
        p.write_text(json.dumps(payload), encoding="utf-8")
        with pytest.raises(ValueError) as exc:
            restore_ledger_backup(ddb, p)
        assert expected_hint in str(exc.value)
        assert ddb.query(Trade).count() == 0
        assert ddb.query(Order).count() == 0

    ddb.close()
    dst_eng.dispose()


def test_intra_file_dedup_and_same_second_distinct_events_preserved(tmp_path: Path):
    dst_eng, ddb = _make_seeded_db(tmp_path / "dedup.db")
    t1 = "2026-12-30T08:30:00.100000+00:00"
    t2 = "2026-12-30T08:30:00.900000+00:00"  # SAME second, different microseconds!
    payload = {
        "capital_ledger": [
            {"reference_id": "DUP-1", "entry_type": "INITIAL", "amount": 25000.0, "balance_after": 25000.0, "mode": "PAPER_RESEARCH", "description": "dup", "verification_status": "PAPER_INITIAL", "created_at": t1},
            {"reference_id": "DUP-1", "entry_type": "INITIAL", "amount": 25000.0, "balance_after": 25000.0, "mode": "PAPER_RESEARCH", "description": "dup", "verification_status": "PAPER_INITIAL", "created_at": t1},
        ],
        "system_logs": [
            {"level": "WARN", "module": "paper_research", "message": "Event A", "metadata_json": "{}", "created_at": t1},
            {"level": "WARN", "module": "paper_research", "message": "Event A", "metadata_json": "{}", "created_at": t1},  # exact dup inside file
            {"level": "WARN", "module": "paper_research", "message": "Event A", "metadata_json": "{}", "created_at": t2},  # same second, diff microsecond!
            {"level": "WARN", "module": "paper_research", "message": "Event B", "metadata_json": "{}", "created_at": t1},  # exact same microsecond, diff message!
        ],
        "notifications": [
            {"channel": "DASHBOARD", "event_type": "E1", "severity": "INFO", "title": "T1", "message": "M1", "status": "RECORDED", "created_at": t1},
            {"channel": "DASHBOARD", "event_type": "E1", "severity": "INFO", "title": "T1", "message": "M1", "status": "RECORDED", "created_at": t1},
            {"channel": "DASHBOARD", "event_type": "E1", "severity": "INFO", "title": "T1", "message": "M2", "status": "RECORDED", "created_at": t1},
        ],
    }
    p = tmp_path / "intra_dedup.json"
    p.write_text(json.dumps(payload), encoding="utf-8")

    r1 = restore_ledger_backup(ddb, p)
    assert r1["restored"]["capital_ledger"] == 1
    assert r1["restored"]["system_logs"] == 3  # exact dup dropped, same-second distinct kept!
    assert r1["restored"]["notifications"] == 2

    r2 = restore_ledger_backup(ddb, p)
    assert all(v == 0 for v in r2["restored"].values())

    ddb.close()
    dst_eng.dispose()


def test_persistent_signal_pipeline_survives_cache_reset_and_backup(client, db_session, tmp_path: Path):
    sp_mod.reset_for_tests()
    now = datetime.now(timezone.utc)
    exch = now - timedelta(seconds=4)

    # Record NO_SIGNAL evaluation + full rejection/entry/exit pipeline events durably in DB
    sp_mod.record_evaluation(
        symbol="NIFTY",
        strategy_code="EMA50_ENGULFING",
        conditions={"ema50_trend": "BULLISH (>EMA50)", "ema50": 25100.0, "close": 25120.0, "pullback": False, "engulfing": False},
        direction="NONE",
        signal_generated=False,
        validation_result="NO_SIGNAL",
        rejection_reason="No pullback candle",
        bar_ts=1798600000,
        data_provider="REST_FALLBACK",
        exchange_timestamp=exch,
        now_utc=now,
        db=db_session,
    )
    sp_mod.record_pipeline_event(
        "SIGNAL_DETECTED",
        symbol="NIFTY",
        contract="NIFTY CE",
        mode="PAPER_RESEARCH",
        direction="CE",
        dedup_key="PERS-SIG-1",
        signal_uid="PERS-SIG-1",
        data_provider="REST_FALLBACK",
        exchange_timestamp=exch,
        reason="Bullish engulfing",
        now_utc=now,
        db=db_session,
    )
    sp_mod.record_pipeline_event(
        "SIGNAL_REJECTED",
        symbol="NIFTY",
        contract="NIFTY 25100 CE",
        mode="PAPER_RESEARCH",
        direction="CE",
        dedup_key="PERS-REJ-1",
        signal_uid="PERS-SIG-1",
        data_provider="REST_FALLBACK",
        exchange_timestamp=exch,
        reason="NO_VERIFIED_OPTION_QUOTE",
        now_utc=now + timedelta(milliseconds=100),
        db=db_session,
    )
    sp_mod.record_pipeline_event(
        "MARKET_DATA_VALIDATING",
        symbol="BANKNIFTY",
        contract="BANKNIFTY 62000 PE",
        mode="PAPER_RESEARCH",
        direction="PE",
        dedup_key="PERS-VAL-1",
        data_provider="REST_FALLBACK",
        exchange_timestamp=exch,
        reason="Checking expiry and quote age",
        now_utc=now + timedelta(milliseconds=200),
        db=db_session,
    )

    # Simulate FULL server restart by wiping in-memory ring buffers completely!
    sp_mod.reset_for_tests()
    assert len(sp_mod._evaluations) == 0
    assert len(sp_mod._pipeline_events) == 0

    # Dashboard API must STILL return complete persisted history from the database!
    resp = client.get("/api/v1/trading/activity?mode=PAPER_RESEARCH")
    assert resp.status_code == 200
    body = resp.json()
    assert body["persistence_source"] == "DATABASE"
    assert body["daily_signal_stats"]["detected"] == 1
    assert body["daily_signal_stats"]["rejected"] == 1
    assert len(body["evaluations"]) == 1
    assert body["evaluations"][0]["data_provider"] == "REST_FALLBACK"
    assert body["evaluations"][0]["data_age_seconds"] is not None
    stages = {e["stage"] for e in body["pipeline_events"]}
    assert {"SIGNAL_DETECTED", "SIGNAL_REJECTED", "MARKET_DATA_VALIDATING"}.issubset(stages)

    # Backup & restore v2.0 also preserves both durable signal tables!
    info = create_ledger_backup(db_session, backup_dir=tmp_path / "sig_bk")
    assert info["counts"]["signal_evaluations"] == 1
    assert info["counts"]["signal_pipeline_events"] == 3

    dst_eng, ddb = _make_seeded_db(tmp_path / "sig_dst.db")
    r1 = restore_ledger_backup(ddb, info["path"])
    assert r1["restored"]["signal_evaluations"] == 1
    assert r1["restored"]["signal_pipeline_events"] == 3
    assert ddb.query(SignalEvaluation).count() == 1
    assert ddb.query(SignalPipelineEvent).count() == 3
    r2 = restore_ledger_backup(ddb, info["path"])
    assert all(v == 0 for v in r2["restored"].values())
    ddb.close()
    dst_eng.dispose()


def test_analytics_capital_ledger_mode_consistency(client, db_session):
    now = datetime(2026, 12, 30, 6, 0, tzinfo=timezone.utc)
    # Seed distinct balances across all 3 isolated ledgers
    db_session.add(CapitalLedger(entry_type="INITIAL", amount=25000.0, balance_after=25000.0, mode="PAPER_RESEARCH", reference_id="PRES-INIT-T", description="pres init", verification_status="PAPER_INITIAL", created_at=now))
    db_session.add(CapitalLedger(entry_type="REALIZED_PNL", amount=719.88, balance_after=25719.88, mode="PAPER_RESEARCH", reference_id="PRES-TRD-T", description="pres pnl", verification_status="REST_FALLBACK", created_at=now))
    db_session.add(CapitalLedger(entry_type="INITIAL", amount=15000.0, balance_after=15000.0, mode="DEMO", reference_id="DEMO-INIT-T", description="demo init", verification_status="SANDBOX_EXECUTION", created_at=now))
    db_session.add(CapitalLedger(entry_type="REALIZED_PNL", amount=-120.50, balance_after=14879.50, mode="DEMO", reference_id="DEMO-TRD-T", description="demo pnl", verification_status="SANDBOX_EXECUTION", created_at=now))
    db_session.commit()

    # PAPER_RESEARCH summary MUST report PAPER_RESEARCH (never PAPER!)
    r_pr = client.get("/api/v1/analytics/capital-ledger?mode=PAPER_RESEARCH")
    assert r_pr.status_code == 200
    d_pr = r_pr.json()
    assert d_pr["summary"]["mode"] == "PAPER_RESEARCH"
    assert d_pr["summary"]["starting_capital"] == 25000.0
    assert d_pr["summary"]["current_capital"] == 25719.88
    assert d_pr["summary"]["realized_profit"] == 719.88
    assert all(i["mode"] == "PAPER_RESEARCH" for i in d_pr["items"])

    # DEMO summary MUST report DEMO
    r_dm = client.get("/api/v1/analytics/capital-ledger?mode=DEMO")
    assert r_dm.status_code == 200
    d_dm = r_dm.json()
    assert d_dm["summary"]["mode"] == "DEMO"
    assert d_dm["summary"]["starting_capital"] == 15000.0
    assert d_dm["summary"]["current_capital"] == 14879.50
    assert d_dm["summary"]["realized_profit"] == -120.50
    assert all(i["mode"] == "DEMO" for i in d_dm["items"])

    # PAPER summary MUST stay isolated at PAPER
    r_pp = client.get("/api/v1/analytics/capital-ledger?mode=PAPER")
    assert r_pp.status_code == 200
    d_pp = r_pp.json()
    assert d_pp["summary"]["mode"] == "PAPER"
    assert all(i["mode"] == "PAPER" for i in d_pp["items"])

    # Invalid mode rejected cleanly
    assert client.get("/api/v1/analytics/capital-ledger?mode=LIVE").status_code == 400


def test_migrate_to_postgres_cleans_temp_files_on_success_and_failure(tmp_path: Path, monkeypatch):
    src_eng, sdb = _make_seeded_db(tmp_path / "mtp_src.db")
    sdb.close()
    src_eng.dispose()
    dst_db_path = tmp_path / "mtp_dst.db"

    tmp_root = Path(tempfile.gettempdir())
    before_dirs = {p.name for p in tmp_root.glob("mig_sqlite_*")}

    # 1. Success path leaves zero leaked temp dirs
    report = mtp_mod.migrate(
        target_url=f"sqlite:///{dst_db_path}",
        source_sqlite=str(tmp_path / "mtp_src.db"),
    )
    assert report["target_dialect"] == "sqlite"
    after_ok_dirs = {p.name for p in tmp_root.glob("mig_sqlite_*")}
    assert after_ok_dirs == before_dirs

    # 2. Failure path (unexpected exception during restore) also cleans up temp dirs!
    def _boom(_db, _path):
        raise RuntimeError("Simulated restore failure")

    monkeypatch.setattr(mtp_mod, "restore_ledger_backup", _boom)
    with pytest.raises(RuntimeError, match="Simulated restore failure"):
        mtp_mod.migrate(
            target_url=f"sqlite:///{dst_db_path}",
            source_sqlite=str(tmp_path / "mtp_src.db"),
        )
    after_fail_dirs = {p.name for p in tmp_root.glob("mig_sqlite_*")}
    assert after_fail_dirs == before_dirs
