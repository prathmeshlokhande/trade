"""SQLAlchemy 2.0 database engine and session management (SQLite WAL / PostgreSQL ready)."""

from pathlib import Path
from typing import Generator

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from backend.app.core.config import get_settings


class Base(DeclarativeBase):
    pass


def _ensure_sqlite_dir(database_url: str) -> None:
    if database_url.startswith("sqlite:///"):
        raw_path = database_url.replace("sqlite:///", "", 1)
        if raw_path and raw_path != ":memory:":
            Path(raw_path).parent.mkdir(parents=True, exist_ok=True)


def _normalize_database_url(url: str) -> str:
    """Auto-normalize Render/Neon/Supabase/Aiven URLs for SQLAlchemy + psycopg3 with TLS.

    - Converts postgres:// and postgresql:// -> postgresql+psycopg://
    - Enforces sslmode=require for remote PostgreSQL hosts unless explicitly set.
    - Leaves sqlite:/// and localhost/127.0.0.1 URLs unchanged.
    """
    norm = url.strip()
    if norm.startswith("postgres://"):
        norm = "postgresql+psycopg://" + norm[len("postgres://") :]
    elif norm.startswith("postgresql://") and "+psycopg" not in norm:
        norm = "postgresql+psycopg://" + norm[len("postgresql://") :]

    if norm.startswith("postgresql+psycopg://"):
        is_local = any(h in norm for h in ("@localhost", "@127.0.0.1", "@[::1]"))
        if not is_local and "sslmode=" not in norm:
            sep = "&" if "?" in norm else "?"
            norm = f"{norm}{sep}sslmode=require"
    return norm


def create_db_engine(database_url: str | None = None, *, require_postgres: bool | None = None):
    settings = get_settings()
    eff_require_pg = settings.require_postgres if require_postgres is None else require_postgres
    raw_url = settings.database_url if database_url is None else database_url
    url = _normalize_database_url(raw_url or "")

    if not url:
        raise RuntimeError("DATABASE_URL is empty or missing; refusing silent SQLite fallback.")
    if eff_require_pg and not url.startswith("postgresql+psycopg://"):
        raise RuntimeError(
            "REQUIRE_POSTGRES=true requires a valid PostgreSQL DATABASE_URL "
            "(postgres://, postgresql://, or postgresql+psycopg://); refusing silent SQLite fallback."
        )

    _ensure_sqlite_dir(url)

    is_sqlite = url.startswith("sqlite")
    connect_args = {"check_same_thread": False} if is_sqlite else {"connect_timeout": 15}
    pool_kwargs = (
        {}
        if is_sqlite
        else {
            # Conservative pool limits safe for Aiven Free (20 max / ~14 usable, NO PgBouncer),
            # leaving headroom for migration CLI (1) + pg_dump backup (1) + admin tasks.
            "pool_size": 2,
            "max_overflow": 3,
            "pool_timeout": 20,
            "pool_recycle": 240,
        }
    )

    engine = create_engine(
        url,
        echo=False,
        future=True,
        pool_pre_ping=not is_sqlite,
        connect_args=connect_args,
        **pool_kwargs,
    )

    if is_sqlite:
        @event.listens_for(engine, "connect")
        def _set_sqlite_pragmas(dbapi_connection, _connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON;")
            cursor.execute("PRAGMA journal_mode=WAL;")
            cursor.execute("PRAGMA synchronous=NORMAL;")
            cursor.close()

    return engine


engine = create_db_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
