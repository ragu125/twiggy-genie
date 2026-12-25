from __future__ import annotations

from collections.abc import Generator
from typing import Any

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings


def create_db_engine(database_url: str, echo: bool = False) -> Engine:
    kwargs: dict[str, Any] = {"echo": echo, "future": True}
    if database_url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
    else:
        kwargs["pool_pre_ping"] = True
        kwargs["pool_size"] = 5
        kwargs["max_overflow"] = 10

    engine = create_engine(database_url, **kwargs)

    if database_url.startswith("sqlite"):

        @event.listens_for(engine, "connect")
        def _enable_sqlite_fk(dbapi_conn: Any, _connection_record: Any) -> None:
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return engine


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
        class_=Session,
    )


_default_engine: Engine | None = None
_default_session_factory: sessionmaker[Session] | None = None


def get_engine(settings: Settings | None = None) -> Engine:
    global _default_engine
    if _default_engine is None:
        cfg = settings or get_settings()
        _default_engine = create_db_engine(cfg.database_url, echo=cfg.sql_echo)
    return _default_engine


def get_session_factory(settings: Settings | None = None) -> sessionmaker[Session]:
    global _default_session_factory
    if _default_session_factory is None:
        _default_session_factory = create_session_factory(get_engine(settings))
    return _default_session_factory


def reset_db_engine() -> None:
    global _default_engine, _default_session_factory
    if _default_engine is not None:
        _default_engine.dispose()
    _default_engine = None
    _default_session_factory = None


def get_db() -> Generator[Session, None, None]:
    db = get_session_factory()()
    try:
        yield db
    finally:
        db.close()


def check_db_connectivity(db: Session) -> bool:
    db.execute(text("SELECT 1"))
    return True
