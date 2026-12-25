from __future__ import annotations

import os
from collections.abc import Generator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from datetime import datetime

from app.api.deps import get_clock
from app.core.clock import Clock, FixedClock, IST
from app.core.config import Settings, get_settings
from app.core.rate_limit import rate_limiter
from app.db.session import create_db_engine, get_db
from app.main import create_app
from scripts.seed import seed_database

BACKEND_DIR = Path(__file__).resolve().parents[1]
DATASET_DIR = BACKEND_DIR.parent / "dataset" / "twiggy_genie_v1"
TEST_JWT_SECRET = "test-secret-key-with-plenty-of-entropy-1234567890abcdef"


@pytest.fixture(scope="session")
def test_db_url(tmp_path_factory: pytest.TempPathFactory) -> str:
    # Supports external TEST_DATABASE_URL (e.g. PostgreSQL) when provided;
    # falls back to an isolated temporary SQLite database file.
    external = os.getenv("TEST_DATABASE_URL")
    if external:
        return external
    db_file = tmp_path_factory.mktemp("twiggy_test_db") / "test_twiggy_genie.db"
    return f"sqlite:///{db_file.as_posix()}"


@pytest.fixture(scope="session")
def alembic_config(test_db_url: str) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", test_db_url)
    return cfg


@pytest.fixture(scope="session")
def migrated_engine(test_db_url: str, alembic_config: Config):
    os.environ["DATABASE_URL"] = test_db_url
    command.upgrade(alembic_config, "head")
    engine = create_db_engine(test_db_url)
    yield engine
    engine.dispose()


@pytest.fixture()
def test_settings(test_db_url: str) -> Settings:
    return Settings(
        database_url=test_db_url,
        jwt_secret=TEST_JWT_SECRET,
        jwt_issuer="twiggy-genie-test",
        jwt_audience="twiggy-genie-test-clients",
        environment="testing",
        enable_eval_token_endpoint=True,
        eval_rate_limit_per_minute=120,
        auth_rate_limit_per_minute=100,
        enforce_open_hours=True,
        allowed_origins="http://localhost:5173",
        dataset_dir=str(DATASET_DIR),
    )


@pytest.fixture()
def db_session(migrated_engine) -> Generator[Session, None, None]:
    session_local = sessionmaker(
        bind=migrated_engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
        class_=Session,
    )
    session = session_local()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


class MutableClock:
    """Mutable deterministic clock allowing tests to step time forward safely."""

    def __init__(self, instant: datetime) -> None:
        self._inner = FixedClock(instant)

    def set(self, instant: datetime) -> None:
        self._inner = FixedClock(instant)

    def now_utc(self) -> datetime:
        return self._inner.now_utc()

    def now_ist(self) -> datetime:
        return self._inner.now_ist()


@pytest.fixture(scope="session")
def seeded_engine(migrated_engine):
    session_local = sessionmaker(
        bind=migrated_engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
        class_=Session,
    )
    with session_local() as db:
        seed_database(db, DATASET_DIR)
    return migrated_engine


@pytest.fixture()
def test_clock() -> MutableClock:
    # 2026-12-24 19:30 IST — inside both 10:00-23:00 and 18:00-02:00 windows
    return MutableClock(datetime(2026, 12, 24, 19, 30, tzinfo=IST))


@pytest.fixture()
def client(
    seeded_engine, test_settings: Settings, test_clock: MutableClock
) -> Generator[TestClient, None, None]:
    rate_limiter.reset()
    session_local = sessionmaker(
        bind=seeded_engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
        class_=Session,
    )

    def _override_get_db() -> Generator[Session, None, None]:
        db = session_local()
        try:
            yield db
        finally:
            db.close()

    app = create_app(
        test_settings,
        session_factory=session_local,
        clock_provider=lambda: test_clock,
    )
    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_clock] = lambda: test_clock

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()
    rate_limiter.reset()
