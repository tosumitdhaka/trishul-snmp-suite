from __future__ import annotations

from collections.abc import Generator
import threading

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings

_ENGINE_LOCK = threading.Lock()
_ENGINES: dict[str, Engine] = {}


def _connect_args(database_url: str) -> dict[str, bool]:
    if database_url.startswith("sqlite"):
        return {"check_same_thread": False}
    return {}


def _configure_sqlite_pragmas(dbapi_connection, _connection_record) -> None:
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.execute("PRAGMA busy_timeout=15000")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA temp_store=MEMORY")
    finally:
        cursor.close()


def _get_engine(database_url: str) -> Engine:
    with _ENGINE_LOCK:
        engine = _ENGINES.get(database_url)
        if engine is not None:
            return engine
        engine = create_engine(
            database_url,
            future=True,
            pool_pre_ping=True,
            connect_args=_connect_args(database_url),
        )
        if database_url.startswith("sqlite"):
            event.listen(engine, "connect", _configure_sqlite_pragmas)
        _ENGINES[database_url] = engine
        return engine


def get_engine(database_url: str | None = None) -> Engine:
    settings = get_settings()
    return _get_engine(database_url or settings.database_url)


def create_session_factory(database_url: str | None = None) -> sessionmaker[Session]:
    return sessionmaker(
        bind=get_engine(database_url),
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
        class_=Session,
    )


def get_db() -> Generator[Session, None, None]:
    session = create_session_factory()()
    try:
        yield session
    finally:
        session.close()


def reset_db_runtime() -> None:
    with _ENGINE_LOCK:
        engines = list(_ENGINES.values())
        _ENGINES.clear()
    for engine in engines:
        try:
            engine.dispose()
        except Exception:
            pass
