from __future__ import annotations

from collections.abc import Generator
import os
import re
import threading
from typing import Any

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings

_ENGINE_LOCK = threading.Lock()
_ENGINES: dict[tuple[str, str | None], Engine] = {}
_SCHEMA_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def is_sqlite_url(database_url: str) -> bool:
    return database_url.strip().lower().startswith("sqlite")


def is_postgres_url(database_url: str) -> bool:
    lowered = database_url.strip().lower()
    return lowered.startswith(("postgresql", "postgres://", "postgres+"))


def _resolve_db_schema(schema: str | None = None) -> str | None:
    raw = schema if schema is not None else os.getenv("TRISHUL_DB_SCHEMA", "")
    normalized = raw.strip()
    if not normalized:
        return None
    if not _SCHEMA_NAME_RE.fullmatch(normalized):
        raise ValueError(f"Invalid TRISHUL_DB_SCHEMA identifier: {normalized!r}")
    return normalized


def _connect_args(database_url: str, *, schema: str | None = None) -> dict[str, Any]:
    if is_sqlite_url(database_url):
        return {"check_same_thread": False}
    if is_postgres_url(database_url) and schema:
        return {"options": f"-csearch_path={schema},public"}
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


def _make_postgres_schema_listener(schema: str):
    def _configure_postgres_search_path(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute(f'SET search_path TO "{schema}", public')
        finally:
            cursor.close()

    return _configure_postgres_search_path


def _get_engine(database_url: str, *, schema: str | None = None) -> Engine:
    is_sqlite = is_sqlite_url(database_url)
    is_postgres = is_postgres_url(database_url)
    effective_schema = _resolve_db_schema(schema) if is_postgres else None
    cache_key = (database_url, effective_schema)

    with _ENGINE_LOCK:
        engine = _ENGINES.get(cache_key)
        if engine is not None:
            return engine
        engine = create_engine(
            database_url,
            future=True,
            pool_pre_ping=True,
            connect_args=_connect_args(database_url, schema=effective_schema),
        )
        if is_sqlite:
            event.listen(engine, "connect", _configure_sqlite_pragmas)
        elif is_postgres and effective_schema:
            event.listen(
                engine,
                "connect",
                _make_postgres_schema_listener(effective_schema),
            )
        _ENGINES[cache_key] = engine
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
