"""Tests for Blueprint/Dockerfile SQLite override removal and REQUIRE_POSTGRES guard."""

from pathlib import Path
import pytest

from backend.app.db.session import create_db_engine

ROOT = Path(__file__).resolve().parents[2]


def test_render_yaml_uses_sync_false_for_database_url():
    text = (ROOT / "render.yaml").read_text(encoding="utf-8")
    assert "sqlite:///./data/ai_algo_trading.db" not in text
    assert "- key: DATABASE_URL" in text
    assert "sync: false" in text
    assert 'key: LIVE_TRADING_ENABLED' in text


def test_dockerfile_does_not_hardcode_sqlite_database_url():
    text = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "DATABASE_URL=sqlite" not in text
    assert "LIVE_TRADING_ENABLED=false" in text


def test_require_postgres_blocks_missing_or_sqlite_url_without_leaking_values():
    with pytest.raises(RuntimeError, match="DATABASE_URL is empty or missing"):
        create_db_engine("", require_postgres=True)

    with pytest.raises(RuntimeError, match="refusing silent SQLite fallback"):
        create_db_engine("sqlite:///./data/ai_algo_trading.db", require_postgres=True)

    # Secret value must NOT appear in error message
    fake_secret = "supersecret_non_pg_token_123"
    with pytest.raises(RuntimeError) as exc:
        create_db_engine(f"mysql://user:{fake_secret}@host/db", require_postgres=True)
    assert fake_secret not in str(exc.value)


def test_require_postgres_accepts_aiven_postgres_uri_and_normalizes_driver_and_tls():
    eng = create_db_engine(
        "postgres://avnadmin:dummy@example.aivencloud.com:12345/defaultdb",
        require_postgres=True,
    )
    try:
        assert eng.dialect.name == "postgresql"
        assert eng.url.drivername == "postgresql+psycopg"
        assert eng.url.query.get("sslmode") == "require"
        assert eng.pool.size() == 2
    finally:
        eng.dispose()
