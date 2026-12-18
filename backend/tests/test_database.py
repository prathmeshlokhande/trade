"""Database schema, seeding, and SQLite pragma tests."""

from sqlalchemy import inspect, text
from backend.app.db.models import BrokerConfig, CapitalLedger, Instrument, Strategy


def test_all_19_tables_created(test_db_engine):
    inspector = inspect(test_db_engine)
    tables = set(inspector.get_table_names())
    expected = {
        "users",
        "instruments",
        "market_ticks",
        "candles",
        "option_chain_snapshots",
        "strategies",
        "strategy_runs",
        "signals",
        "orders",
        "positions",
        "trades",
        "capital_ledger",
        "risk_events",
        "backtest_runs",
        "broker_configs",
        "notifications",
        "system_settings",
        "audit_logs",
        "system_logs",
    }
    assert expected.issubset(tables)
    assert len(expected) == 19


def test_sqlite_wal_and_foreign_keys_enabled(test_db_engine):
    with test_db_engine.connect() as conn:
        fk = conn.execute(text("PRAGMA foreign_keys;")).scalar()
        jm = conn.execute(text("PRAGMA journal_mode;")).scalar()
    assert fk == 1
    assert str(jm).lower() == "wal"


def test_seed_is_idempotent_and_safe(db_session):
    assert db_session.query(Instrument).count() == 3
    assert db_session.query(Strategy).count() == 20
    assert db_session.query(BrokerConfig).count() == 5
    assert db_session.query(CapitalLedger).count() == 1

    # All 20 strategies start disabled, implemented as unit-ready unvalidated modules
    strategies = db_session.query(Strategy).all()
    assert all(not s.is_enabled for s in strategies)
    assert all(s.is_implemented for s in strategies)

    # Initial virtual capital is INR 25,000
    ledger = db_session.query(CapitalLedger).first()
    assert ledger.balance_after == 25000.0
    assert ledger.verification_status == "SIMULATED"
