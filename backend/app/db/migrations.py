"""Lightweight versioned schema migrations tracker (SQLite & PostgreSQL compatible)."""

from datetime import datetime, timezone
from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine


MIGRATIONS = [
    ("001_initial_19_tables", "Core 19-table normalized SQLAlchemy schema"),
    ("002_operational_indexes", "Additional composite index for order & trade queries"),
    ("003_position_live_telemetry", "Add strategy_code, lot_size, verification_status to positions"),
    ("004_persistent_signal_pipeline", "Add durable signal_evaluations and signal_pipeline_events tables"),
    ("005_capital_ledger_unique_ref", "Partial unique index on capital_ledger (mode, reference_id) where reference_id IS NOT NULL"),
]


def _ensure_column(conn, table: str, col_name: str, col_ddl: str) -> None:
    insp = inspect(conn)
    if table not in insp.get_table_names():
        return
    cols = {c["name"] for c in insp.get_columns(table)}
    if col_name not in cols:
        conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_ddl}"))


def run_migrations(engine: Engine) -> list[str]:
    applied_now: list[str] = []
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version VARCHAR(64) PRIMARY KEY,
                    description VARCHAR(255) NOT NULL,
                    applied_at VARCHAR(64) NOT NULL
                )
                """
            )
        )
        existing = {row[0] for row in conn.execute(text("SELECT version FROM schema_migrations")).fetchall()}

        for version, desc in MIGRATIONS:
            if version in existing:
                continue
            if version == "002_operational_indexes":
                conn.execute(text("CREATE INDEX IF NOT EXISTS ix_orders_status_mode ON orders (status, mode)"))
                conn.execute(text("CREATE INDEX IF NOT EXISTS ix_trades_mode_ver ON trades (mode, verification_status)"))
            elif version == "003_position_live_telemetry":
                _ensure_column(conn, "positions", "strategy_code", "VARCHAR(48)")
                _ensure_column(conn, "positions", "lot_size", "INTEGER")
                _ensure_column(conn, "positions", "verification_status", "VARCHAR(32)")
            elif version == "004_persistent_signal_pipeline":
                from backend.app.db import models as _models  # noqa: F401
                from backend.app.db.session import Base
                Base.metadata.create_all(
                    bind=conn,
                    tables=[
                        _models.SignalEvaluation.__table__,
                        _models.SignalPipelineEvent.__table__,
                    ],
                )
            elif version == "005_capital_ledger_unique_ref":
                dups = conn.execute(
                    text(
                        """
                        SELECT mode, reference_id, COUNT(*) AS cnt
                        FROM capital_ledger
                        WHERE reference_id IS NOT NULL
                        GROUP BY mode, reference_id
                        HAVING COUNT(*) > 1
                        """
                    )
                ).fetchall()
                if dups:
                    dup_desc = ", ".join(f"(mode={r[0]}, reference_id={r[1]}, count={r[2]})" for r in dups)
                    raise RuntimeError(
                        f"Cannot create uq_capital_ledger_mode_ref: duplicate non-null (mode, reference_id) rows found: {dup_desc}. "
                        "Refusing to delete or overwrite historical records."
                    )
                conn.execute(
                    text(
                        """
                        CREATE UNIQUE INDEX IF NOT EXISTS uq_capital_ledger_mode_ref
                        ON capital_ledger (mode, reference_id)
                        WHERE reference_id IS NOT NULL
                        """
                    )
                )
            conn.execute(
                text("INSERT INTO schema_migrations (version, description, applied_at) VALUES (:v, :d, :t)"),
                {"v": version, "d": desc, "t": datetime.now(timezone.utc).isoformat()},
            )
            applied_now.append(version)
    return applied_now
