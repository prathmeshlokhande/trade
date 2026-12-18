"""Pytest fixtures providing an isolated SQLite database per test session."""

from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from backend.app.db.seed import seed_database
from backend.app.db.session import Base, create_db_engine, get_db
from backend.app.main import create_app


@pytest.fixture(scope="function")
def test_db_engine(tmp_path: Path):
    db_file = tmp_path / "test_algo.db"
    engine = create_db_engine(f"sqlite:///{db_file.as_posix()}")
    from backend.app.db import models as _models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    yield engine
    engine.dispose()


@pytest.fixture(scope="function")
def db_session(test_db_engine):
    TestingSessionLocal = sessionmaker(bind=test_db_engine, autoflush=False, autocommit=False, expire_on_commit=False)
    session = TestingSessionLocal()
    seed_database(session)
    try:
        yield session
    finally:
        session.close()


@pytest.fixture(scope="function")
def client(test_db_engine, monkeypatch):
    TestingSessionLocal = sessionmaker(bind=test_db_engine, autoflush=False, autocommit=False, expire_on_commit=False)
    seed_session = TestingSessionLocal()
    seed_database(seed_session)
    seed_session.close()

    # Patch WS session factory and startup init_db to use isolated test engine.
    import backend.app.api.ws as ws_mod
    import backend.app.main as main_mod

    monkeypatch.setattr(ws_mod, "SessionLocal", TestingSessionLocal)
    monkeypatch.setattr(main_mod, "init_db", lambda: None)

    app = create_app()

    def _override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as c:
        yield c
