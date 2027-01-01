"""Safe, idempotent SQLite / API-snapshot -> PostgreSQL migration & reconciliation tool.

SECURITY:
- Reads target DATABASE_URL strictly from environment (or explicit CLI flag).
- NEVER prints database credentials, hosts, tokens, or connection URLs.
- NEVER deletes or overwrites existing records in the target database.

Usage (PowerShell / Linux):
  python -m scripts.migrate_to_postgres --source-snapshot backups/historical_snapshot_2026_12_29.json
  python -m scripts.migrate_to_postgres --source-sqlite data/ai_algo_trading.db
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile
from sqlalchemy.orm import sessionmaker

from backend.app.db.backup import (
    convert_render_snapshot_to_backup,
    create_ledger_backup,
    restore_ledger_backup,
)
from backend.app.db.migrations import run_migrations
from backend.app.db.models import CapitalLedger, Order, Position, Trade
from backend.app.db.seed import seed_database
from backend.app.db.session import Base, create_db_engine


def _summarize_db(db) -> dict:
    modes = ("PAPER_RESEARCH", "PAPER", "DEMO")
    per_mode = {}
    for m in modes:
        trades = db.query(Trade).filter(Trade.mode == m).all()
        led = db.query(CapitalLedger).filter(CapitalLedger.mode == m).order_by(CapitalLedger.id.desc()).first()
        per_mode[m] = {
            "trades": len(trades),
            "orders": db.query(Order).filter(Order.mode == m).count(),
            "positions": db.query(Position).filter(Position.mode == m).count(),
            "ledger_rows": db.query(CapitalLedger).filter(CapitalLedger.mode == m).count(),
            "gross_pnl": round(sum(float(t.gross_pnl) for t in trades), 2),
            "charges": round(sum(float(t.total_charges) for t in trades), 2),
            "net_pnl": round(sum(float(t.net_pnl) for t in trades), 2),
            "closing_balance": round(float(led.balance_after), 2) if led else None,
        }
    return per_mode


def migrate(
    *,
    target_url: str,
    source_snapshot: str | None = None,
    source_sqlite: str | None = None,
    expected_sha256: str | None = None,
) -> dict:
    if not source_snapshot and not source_sqlite:
        raise ValueError("Specify either --source-snapshot or --source-sqlite.")

    tmp_files: list[Path] = []
    tmp_dirs: list[tempfile.TemporaryDirectory] = []
    try:
        if source_snapshot:
            snap_path = Path(source_snapshot)
            if not snap_path.exists():
                raise FileNotFoundError(f"Snapshot file not found: {snap_path}")
            actual_sha = hashlib.sha256(snap_path.read_bytes()).hexdigest().lower()
            if expected_sha256 and actual_sha != expected_sha256.strip().lower():
                raise ValueError(
                    f"Snapshot SHA-256 mismatch! Expected {expected_sha256.lower()}, got {actual_sha}. Aborting migration."
                )
            canonical = convert_render_snapshot_to_backup(snap_path)
            fd, name = tempfile.mkstemp(prefix="mig_canonical_", suffix=".json")
            os.close(fd)
            tmp_file = Path(name)
            tmp_files.append(tmp_file)
            tmp_file.write_text(json.dumps(canonical, indent=2), encoding="utf-8")
            backup_path = tmp_file
            source_counts = {
                "capital_ledger": len(canonical["capital_ledger"]),
                "orders": len(canonical["orders"]),
                "positions": len(canonical["positions"]),
                "trades": len(canonical["trades"]),
            }
        else:
            src_eng = create_db_engine(f"sqlite:///{Path(source_sqlite).resolve()}")
            SrcSession = sessionmaker(bind=src_eng)
            src_db = SrcSession()
            try:
                tmp_dir_obj = tempfile.TemporaryDirectory(prefix="mig_sqlite_")
                tmp_dirs.append(tmp_dir_obj)
                info = create_ledger_backup(src_db, backup_dir=tmp_dir_obj.name)
                backup_path = Path(info["path"])
                tmp_files.append(backup_path)
                source_counts = info["counts"]
            finally:
                src_db.close()
                src_eng.dispose()

        dst_eng = create_db_engine(target_url)
        dialect = dst_eng.dialect.name
        Base.metadata.create_all(bind=dst_eng)
        migrations_applied = run_migrations(dst_eng)
        DstSession = sessionmaker(bind=dst_eng)
        dst_db = DstSession()
        try:
            seed_database(dst_db)
            before = _summarize_db(dst_db)
            restored = restore_ledger_backup(dst_db, backup_path)
            after = _summarize_db(dst_db)
        finally:
            dst_db.close()
            dst_eng.dispose()

        return {
            "target_dialect": dialect,
            "migrations_applied": migrations_applied,
            "source_counts": source_counts,
            "restored": restored["restored"],
            "before": before,
            "after": after,
        }
    finally:
        for tf in tmp_files:
            try:
                if tf.exists():
                    tf.unlink()
            except OSError:
                pass
        for td in tmp_dirs:
            try:
                td.cleanup()
            except OSError:
                pass


def main() -> None:
    parser = argparse.ArgumentParser(description="Safe idempotent migration to PostgreSQL via DATABASE_URL")
    parser.add_argument("--source-snapshot", help="Path to API snapshot JSON (e.g. backups/historical_snapshot_2026_12_29.json)")
    parser.add_argument("--source-sqlite", help="Path to source SQLite .db file")
    parser.add_argument("--expected-sha256", default="", help="Verify snapshot SHA-256 before importing")
    parser.add_argument("--target-env", default="DATABASE_URL", help="Env var holding target database URL (never printed)")
    args = parser.parse_args()

    target_url = os.getenv(args.target_env, "").strip()
    if not target_url:
        raise SystemExit(f"ERROR: Environment variable {args.target_env} is not set. Aborting without changes.")

    report = migrate(
        target_url=target_url,
        source_snapshot=args.source_snapshot,
        source_sqlite=args.source_sqlite,
        expected_sha256=args.expected_sha256 or None,
    )
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
