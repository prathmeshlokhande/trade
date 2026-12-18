"""Lightweight versioned schema migrations tracker (SQLite & PostgreSQL compatible)."""

from datetime import datetime, timezone
from sqlalchemy import text
from sqlalchemy.engine import Engine


MIGRATIONS = [
    ("001_initial_19_tables", "Core 19-table normalized SQLAlchemy schema"),
    ("002_operational_indexes", "Additional composite index for order & trade queries"),
]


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
            conn.execute(
                text("INSERT INTO schema_migrations (version, description, applied_at) VALUES (:v, :d, :t)"),
                {"v": version, "d": desc, "t": datetime.now(timezone.utc).isoformat()},
            )
            applied_now.append(version)
    return applied_now
