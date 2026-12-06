"""Dialect-aware full-text search adapter for notification events.

SQLite uses the FTS5 virtual table ``notification_event_search`` (created by
Alembic migrations). PostgreSQL uses native ``to_tsvector('simple', ...)``
expressions directly against ``notification_events``, requiring no shadow
index table.
"""
from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any, Protocol, runtime_checkable

import sqlalchemy as sa
from sqlalchemy import Text, cast, func, literal_column, select, text
from sqlalchemy.orm import Session

from app.models import NotificationEvent

_SEARCH_TOKEN_RE = re.compile(r"[0-9A-Za-z_:-]+")
_DELETE_CHUNK_SIZE = 500


@runtime_checkable
class NotificationSearchAdapter(Protocol):
    """Protocol for indexing, querying, and pruning notification event search."""

    def index_event(
        self,
        session: Session,
        *,
        event_id: int,
        direction: str,
        notification_name: str,
        notification_oid: str,
        source_host: str,
        target_host: str,
        community: str,
        event_text: str,
        bundle_set_id: int | None = None,
        pdu_type: str = "",
        notification_description: str = "",
    ) -> None: ...

    def build_search_filter(self, query_text: str) -> Any | None: ...

    def delete_by_event_id(self, session: Session, event_id: int) -> None: ...

    def delete_by_direction(self, session: Session, direction: str) -> None: ...

    def delete_all(self, session: Session) -> None: ...

    def delete_by_event_ids(
        self, session: Session, event_ids: Sequence[int]
    ) -> None: ...


class SqliteFts5SearchAdapter:
    """SQLite FTS5 search adapter backed by ``notification_event_search``."""

    @staticmethod
    def _fts_query(query: str) -> str:
        tokens = [token.lower() for token in _SEARCH_TOKEN_RE.findall(query)]
        if not tokens:
            return ""
        return " AND ".join(f'"{token}"*' for token in tokens)

    def index_event(
        self,
        session: Session,
        *,
        event_id: int,
        direction: str,
        notification_name: str,
        notification_oid: str,
        source_host: str,
        target_host: str,
        community: str,
        event_text: str,
        bundle_set_id: int | None = None,
        pdu_type: str = "",
        notification_description: str = "",
    ) -> None:
        session.execute(
            text(
                """
                INSERT INTO notification_event_search (
                    event_id,
                    bundle_set_id,
                    direction,
                    pdu_type,
                    community,
                    source_host,
                    target_host,
                    notification_name,
                    notification_oid,
                    notification_description,
                    event_text
                ) VALUES (
                    :event_id,
                    :bundle_set_id,
                    :direction,
                    :pdu_type,
                    :community,
                    :source_host,
                    :target_host,
                    :notification_name,
                    :notification_oid,
                    :notification_description,
                    :event_text
                )
                """
            ),
            {
                "event_id": str(event_id),
                "bundle_set_id": "" if bundle_set_id is None else str(bundle_set_id),
                "direction": direction,
                "pdu_type": pdu_type or "",
                "community": community or "",
                "source_host": source_host or "",
                "target_host": target_host or "",
                "notification_name": notification_name or "",
                "notification_oid": notification_oid or "",
                "notification_description": notification_description or "",
                "event_text": event_text or "",
            },
        )

    def build_search_filter(self, query_text: str) -> Any | None:
        fts_query = self._fts_query(query_text)
        if not fts_query:
            return None
        fts_subquery = (
            text(
                "SELECT CAST(event_id AS INTEGER) AS event_id "
                "FROM notification_event_search "
                "WHERE notification_event_search MATCH :fts_query"
            )
            .bindparams(fts_query=fts_query)
            .columns(sa.column("event_id", sa.Integer))
            .subquery()
        )
        return NotificationEvent.id.in_(select(fts_subquery.c.event_id))

    def delete_by_event_id(self, session: Session, event_id: int) -> None:
        session.execute(
            text("DELETE FROM notification_event_search WHERE event_id = :event_id"),
            {"event_id": str(int(event_id))},
        )

    def delete_by_direction(self, session: Session, direction: str) -> None:
        session.execute(
            text("DELETE FROM notification_event_search WHERE direction = :direction"),
            {"direction": direction},
        )

    def delete_all(self, session: Session) -> None:
        session.execute(text("DELETE FROM notification_event_search"))

    def delete_by_event_ids(
        self, session: Session, event_ids: Sequence[int]
    ) -> None:
        str_ids = [str(int(eid)) for eid in event_ids]
        if not str_ids:
            return
        stmt = text(
            "DELETE FROM notification_event_search WHERE event_id IN :event_ids"
        ).bindparams(sa.bindparam("event_ids", expanding=True))
        for start in range(0, len(str_ids), _DELETE_CHUNK_SIZE):
            chunk = str_ids[start : start + _DELETE_CHUNK_SIZE]
            session.execute(stmt, {"event_ids": chunk})


class PostgresTsvectorSearchAdapter:
    """PostgreSQL native full-text search adapter using ``to_tsvector``."""

    def index_event(
        self,
        session: Session,
        *,
        event_id: int,
        direction: str,
        notification_name: str,
        notification_oid: str,
        source_host: str,
        target_host: str,
        community: str,
        event_text: str,
        bundle_set_id: int | None = None,
        pdu_type: str = "",
        notification_description: str = "",
    ) -> None:
        return None

    def build_search_filter(self, query_text: str) -> Any | None:
        normalized = (query_text or "").strip()
        if not normalized:
            return None
        document = (
            func.coalesce(NotificationEvent.notification_name, "")
            .op("||")(" ")
            .op("||")(func.coalesce(NotificationEvent.notification_oid, ""))
            .op("||")(" ")
            .op("||")(func.coalesce(NotificationEvent.source_host, ""))
            .op("||")(" ")
            .op("||")(func.coalesce(NotificationEvent.target_host, ""))
            .op("||")(" ")
            .op("||")(func.coalesce(cast(NotificationEvent.event_json, Text), ""))
        )
        return func.to_tsvector(literal_column("'simple'"), document).op("@@")(
            func.plainto_tsquery(literal_column("'simple'"), normalized)
        )

    def delete_by_event_id(self, session: Session, event_id: int) -> None:
        return None

    def delete_by_direction(self, session: Session, direction: str) -> None:
        return None

    def delete_all(self, session: Session) -> None:
        return None

    def delete_by_event_ids(
        self, session: Session, event_ids: Sequence[int]
    ) -> None:
        return None


_SQLITE_ADAPTER = SqliteFts5SearchAdapter()
_POSTGRES_ADAPTER = PostgresTsvectorSearchAdapter()


def _resolve_dialect_name(session_or_dialect: Any) -> str:
    if isinstance(session_or_dialect, str):
        raw = session_or_dialect.strip().lower()
        if "://" in raw:
            raw = raw.split("://", 1)[0]
        return raw.split("+", 1)[0]
    if hasattr(session_or_dialect, "get_bind"):
        bind = session_or_dialect.get_bind()
        if bind is not None and hasattr(bind, "dialect"):
            return str(bind.dialect.name).lower()
    if hasattr(session_or_dialect, "dialect"):
        return str(session_or_dialect.dialect.name).lower()
    if hasattr(session_or_dialect, "name"):
        return str(session_or_dialect.name).lower()
    raise TypeError(
        f"Cannot determine SQLAlchemy dialect from {type(session_or_dialect).__name__!r}"
    )


def get_search_adapter(session_or_dialect: Any) -> NotificationSearchAdapter:
    """Return the notification search adapter matching the active SQL dialect."""
    dialect_name = _resolve_dialect_name(session_or_dialect)
    if dialect_name in ("postgresql", "postgres"):
        return _POSTGRES_ADAPTER
    if dialect_name == "sqlite":
        return _SQLITE_ADAPTER
    raise ValueError(
        f"Unsupported database dialect for notification search: {dialect_name!r}"
    )
