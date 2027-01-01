"""Pre-migration hardening tests:
- DEMO ₹15,000 fallback consistency (analytics vs live-paper vs demo_orchestrator) with zero auto-created rows
- Partial unique index uq_capital_ledger_mode_ref (blocks duplicate non-null (mode, ref), allows NULLs & cross-mode refs)
- Migration 005 aborts cleanly on pre-existing duplicates without deleting records
- Concurrent INITIAL ledger creation & repeated application startups
- Consecutive-day capital carry-forward (EOD does not reset capital, daily vs lifetime separated, 3-mode isolation)
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
import threading
import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from backend.app.core.config import get_settings
from backend.app.db.migrations import run_migrations
from backend.app.db.models import CapitalLedger
from backend.app.db.seed import seed_database
from backend.app.db.session import Base
from backend.app.engines import demo_orchestrator as demo_mod
from backend.app.engines import paper_research as pr_mod
from backend.app.engines import signal_pipeline as sp_mod


def _make_wal_engine(db_path: Path):
    eng = create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )

    @event.listens_for(eng, "connect")
    def _pragmas(dbapi_conn, _rec):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL;")
        cur.execute("PRAGMA busy_timeout=15000;")
        cur.close()

    return eng


def test_demo_15000_fallback_consistency_and_no_auto_row_creation(client, db_session, monkeypatch):
    monkeypatch.setenv("INITIAL_CAPITAL_INR", "15000")
    get_settings.cache_clear()
    try:
        # Ensure DEMO starts with ZERO ledger rows
        assert db_session.query(CapitalLedger).filter(CapitalLedger.mode == "DEMO").count() == 0

        # 1. /api/v1/analytics/capital-ledger?mode=DEMO must report ₹15,000 (NOT ₹25,000!)
        r_led = client.get("/api/v1/analytics/capital-ledger?mode=DEMO")
        assert r_led.status_code == 200
        d_led = r_led.json()
        assert d_led["summary"]["mode"] == "DEMO"
        assert d_led["summary"]["starting_capital"] == 15000.0
        assert d_led["summary"]["current_capital"] == 15000.0
        assert d_led["summary"]["available_capital"] == 15000.0
        assert d_led["items"] == []

        # 2. /api/v1/trading/live-paper?mode=DEMO must match exactly at ₹15,000
        r_lp = client.get("/api/v1/trading/live-paper?mode=DEMO")
        assert r_lp.status_code == 200
        s_lp = r_lp.json()["summary"]
        assert s_lp["starting_capital"] == 15000.0
        assert s_lp["current_capital"] == 15000.0
        assert s_lp["available_capital"] == 15000.0

        # 3. Read-only GETs must NEVER auto-create DEMO ledger rows!
        assert db_session.query(CapitalLedger).filter(CapitalLedger.mode == "DEMO").count() == 0

        # 4. Explicit DEMO initialization uses configured INITIAL_CAPITAL_INR=15000
        bal = demo_mod._ensure_demo_ledger(db_session)
        assert bal == 15000.0
        demo_rows = db_session.query(CapitalLedger).filter(CapitalLedger.mode == "DEMO").all()
        assert len(demo_rows) == 1
        assert demo_rows[0].reference_id == "DEMO-INIT-001"
        assert demo_rows[0].amount == 15000.0
    finally:
        get_settings.cache_clear()


def test_partial_unique_index_enforces_mode_ref_and_allows_nulls_and_cross_mode(tmp_path: Path):
    eng = _make_wal_engine(tmp_path / "uniq.db")
    Base.metadata.create_all(bind=eng)
    run_migrations(eng)
    Session = sessionmaker(bind=eng)
    db = Session()
    now = datetime(2027, 1, 1, 6, 0, tzinfo=timezone.utc)

    db.add(CapitalLedger(entry_type="INITIAL", amount=25000.0, balance_after=25000.0, mode="PAPER_RESEARCH", reference_id="SHARED-REF", description="pr", verification_status="PAPER_INITIAL", created_at=now))
    # Same reference_id in a DIFFERENT mode MUST be allowed (strict mode isolation!)
    db.add(CapitalLedger(entry_type="INITIAL", amount=15000.0, balance_after=15000.0, mode="DEMO", reference_id="SHARED-REF", description="demo", verification_status="SANDBOX_EXECUTION", created_at=now))
    # Multiple NULL reference_id rows MUST be allowed (partial unique index!)
    db.add(CapitalLedger(entry_type="DEPOSIT", amount=100.0, balance_after=25100.0, mode="PAPER_RESEARCH", reference_id=None, description="null1", verification_status="PAPER_INITIAL", created_at=now))
    db.add(CapitalLedger(entry_type="DEPOSIT", amount=100.0, balance_after=25200.0, mode="PAPER_RESEARCH", reference_id=None, description="null2", verification_status="PAPER_INITIAL", created_at=now))
    db.commit()

    # Duplicate non-null (mode, reference_id) MUST raise IntegrityError!
    db.add(CapitalLedger(entry_type="INITIAL", amount=25000.0, balance_after=25000.0, mode="PAPER_RESEARCH", reference_id="SHARED-REF", description="dup", verification_status="PAPER_INITIAL", created_at=now))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()

    assert db.query(CapitalLedger).count() == 4
    db.close()
    eng.dispose()


def test_migration_005_refuses_existing_duplicates_without_deleting_rows(tmp_path: Path):
    eng = _make_wal_engine(tmp_path / "pre_dup.db")
    with eng.begin() as conn:
        # Simulate a legacy DB table created BEFORE the partial unique index existed
        conn.execute(
            text(
                """
                CREATE TABLE capital_ledger (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    entry_type VARCHAR(32) NOT NULL,
                    amount FLOAT NOT NULL,
                    balance_after FLOAT NOT NULL,
                    mode VARCHAR(16) NOT NULL,
                    reference_id VARCHAR(64),
                    description VARCHAR(255) NOT NULL,
                    verification_status VARCHAR(24) NOT NULL,
                    created_at DATETIME NOT NULL
                )
                """
            )
        )
        conn.execute(
            text(
                """
                INSERT INTO capital_ledger (entry_type, amount, balance_after, mode, reference_id, description, verification_status, created_at)
                VALUES
                    ('INITIAL', 25000, 25000, 'PAPER_RESEARCH', 'PRES-INIT-001', 'row1', 'PAPER_INITIAL', '2026-12-24 00:00:00'),
                    ('INITIAL', 25000, 25000, 'PAPER_RESEARCH', 'PRES-INIT-001', 'row2', 'PAPER_INITIAL', '2026-12-25 00:00:00')
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE TABLE schema_migrations (
                    version VARCHAR(64) PRIMARY KEY,
                    description VARCHAR(255) NOT NULL,
                    applied_at VARCHAR(64) NOT NULL
                )
                """
            )
        )
        conn.execute(
            text(
                """
                INSERT INTO schema_migrations (version, description, applied_at) VALUES
                    ('001_initial_19_tables', 'prior', '2026-12-24T00:00:00+00:00'),
                    ('002_operational_indexes', 'prior', '2026-12-24T00:00:00+00:00'),
                    ('003_position_live_telemetry', 'prior', '2026-12-24T00:00:00+00:00'),
                    ('004_persistent_signal_pipeline', 'prior', '2026-12-24T00:00:00+00:00')
                """
            )
        )
    with pytest.raises(RuntimeError, match="PRES-INIT-001"):
        run_migrations(eng)

    # Confirm BOTH historical rows were preserved untouched!
    with eng.connect() as conn:
        cnt = conn.execute(text("SELECT COUNT(*) FROM capital_ledger")).scalar_one()
        assert cnt == 2
    eng.dispose()


def test_concurrent_initial_ledger_creation_and_repeated_startups(tmp_path: Path):
    db_file = tmp_path / "concurrent.db"
    eng = _make_wal_engine(db_file)
    Base.metadata.create_all(bind=eng)
    run_migrations(eng)
    Session = sessionmaker(bind=eng)

    # Seed non-ledger reference tables once cleanly first, then race INITIAL creation across threads
    barrier = threading.Barrier(6)

    def _worker(kind: str):
        db = Session()
        try:
            barrier.wait(timeout=10)
            if kind == "pr":
                return pr_mod._ensure_research_ledger(db)
            elif kind == "demo":
                return demo_mod._ensure_demo_ledger(db)
            else:
                seed_database(db)
                return 0.0
        finally:
            db.close()

    with ThreadPoolExecutor(max_workers=6) as ex:
        results = list(ex.map(_worker, ["pr", "pr", "pr", "demo", "demo", "demo"]))
    assert len(results) == 6

    # Repeated startups (seed_database + run_migrations) must stay strictly idempotent
    for _ in range(3):
        run_migrations(eng)
        s = Session()
        seed_database(s)
        pr_mod._ensure_research_ledger(s)
        demo_mod._ensure_demo_ledger(s)
        s.close()

    verify_db = Session()
    assert verify_db.query(CapitalLedger).filter(CapitalLedger.mode == "PAPER_RESEARCH", CapitalLedger.entry_type == "INITIAL").count() == 1
    assert verify_db.query(CapitalLedger).filter(CapitalLedger.mode == "DEMO", CapitalLedger.entry_type == "INITIAL").count() == 1
    verify_db.close()
    eng.dispose()


def test_consecutive_day_carry_forward_and_three_mode_isolation(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("INITIAL_CAPITAL_INR", "15000")
    get_settings.cache_clear()
    try:
        db_file = tmp_path / "carry3.db"
        eng = _make_wal_engine(db_file)
        Base.metadata.create_all(bind=eng)
        run_migrations(eng)
        Session = sessionmaker(bind=eng)
        db = Session()
        seed_database(db)
        demo_mod._ensure_demo_ledger(db)

        # Day 1 trade & EOD close in PAPER_RESEARCH
        d1 = datetime(2026, 12, 28, 4, 30, tzinfo=timezone.utc)
        e1 = pr_mod.submit_research_entry(
            db,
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
            data_source_label="UPSTOX_V2_REST",
            exchange_timestamp=d1,
            now_utc=d1,
            _allow_test_fixture=True,
        )
        c1 = pr_mod.tick_research_position(db, e1["position_id"], 120.0, now_utc=datetime(2026, 12, 28, 9, 46, tzinfo=timezone.utc))
        day1_close = c1["balance_after"]
        db.close()
        eng.dispose()
        sp_mod.reset_for_tests()

        # Day 2 restart: previous closing balance becomes next session's opening balance
        eng2 = _make_wal_engine(db_file)
        Session2 = sessionmaker(bind=eng2)
        db2 = Session2()
        run_migrations(eng2)
        seed_database(db2)

        assert pr_mod._ensure_research_ledger(db2) == day1_close
        assert db2.query(CapitalLedger).filter(CapitalLedger.mode == "PAPER_RESEARCH", CapitalLedger.entry_type == "INITIAL").count() == 1
        assert pr_mod._mode_current_capital(db2, "PAPER") == 15000.0
        assert pr_mod._mode_current_capital(db2, "DEMO") == 15000.0

        # Day 2 trade verifies daily P&L separated from lifetime capital
        d2 = datetime(2026, 12, 29, 4, 30, tzinfo=timezone.utc)
        e2 = pr_mod.submit_research_entry(
            db2,
            symbol="NIFTY",
            option_type="PE",
            strike=25200.0,
            expiry_date="2026-12-29",
            entry_price=100.0,
            technical_stop_loss=90.0,
            bid=99.5,
            ask=100.5,
            volume=5000,
            open_interest=50000,
            data_source_label="UPSTOX_V2_REST",
            exchange_timestamp=d2,
            now_utc=d2,
            _allow_test_fixture=True,
        )
        c2 = pr_mod.tick_research_position(db2, e2["position_id"], 110.0, now_utc=datetime(2026, 12, 29, 9, 46, tzinfo=timezone.utc))
        snap = pr_mod.build_live_paper_snapshot(db2, "PAPER_RESEARCH")
        assert snap["summary"]["starting_capital"] == 25000.0
        assert snap["summary"]["current_capital"] == round(day1_close + c2["net_pnl"], 2)
        assert snap["summary"]["realized_pnl"] == round(c1["net_pnl"] + c2["net_pnl"], 2)
        # PAPER and DEMO remain strictly isolated at ₹15,000
        assert pr_mod._mode_current_capital(db2, "PAPER") == 15000.0
        assert pr_mod._mode_current_capital(db2, "DEMO") == 15000.0
        db2.close()
        eng2.dispose()
    finally:
        get_settings.cache_clear()
