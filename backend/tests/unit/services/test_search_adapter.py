from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select, text
from sqlalchemy.dialects import postgresql, sqlite

from app.db.search import (
    NotificationSearchAdapter,
    PostgresTsvectorSearchAdapter,
    SqliteFts5SearchAdapter,
    get_search_adapter,
)
from app.db.session import (
    _connect_args,
    _make_postgres_schema_listener,
    _resolve_db_schema,
    is_postgres_url,
    is_sqlite_url,
)
from app.models import NotificationEvent
from app.services.state_store import StateStore, _build_increment_counter_stmt

pytestmark = pytest.mark.unit


def test_get_search_adapter_dispatches_by_dialect(isolated_db):
    with isolated_db["session_factory"]() as session:
        session_adapter = get_search_adapter(session)
        assert isinstance(session_adapter, SqliteFts5SearchAdapter)
        assert isinstance(session_adapter, NotificationSearchAdapter)

    assert isinstance(get_search_adapter(sqlite.dialect()), SqliteFts5SearchAdapter)
    assert isinstance(get_search_adapter("sqlite"), SqliteFts5SearchAdapter)
    assert isinstance(get_search_adapter("sqlite:///tmp/test.db"), SqliteFts5SearchAdapter)

    pg_adapter = get_search_adapter(postgresql.dialect())
    assert isinstance(pg_adapter, PostgresTsvectorSearchAdapter)
    assert isinstance(pg_adapter, NotificationSearchAdapter)
    assert isinstance(get_search_adapter("postgresql"), PostgresTsvectorSearchAdapter)
    assert isinstance(
        get_search_adapter("postgresql+psycopg://user:pass@localhost/trishul"),
        PostgresTsvectorSearchAdapter,
    )
    assert isinstance(
        get_search_adapter("postgres://user:pass@localhost/trishul"),
        PostgresTsvectorSearchAdapter,
    )

    with pytest.raises(ValueError, match="Unsupported database dialect"):
        get_search_adapter("mysql")


def test_postgres_tsvector_adapter_compiles_valid_sql_and_noops_mutations():
    adapter = PostgresTsvectorSearchAdapter()

    assert adapter.build_search_filter("") is None
    assert adapter.build_search_filter("   ") is None

    filter_expr = adapter.build_search_filter("linkDown router-1")
    assert filter_expr is not None

    stmt = select(NotificationEvent).where(filter_expr)
    compiled = stmt.compile(dialect=postgresql.dialect())
    sql = str(compiled)

    assert "to_tsvector('simple'," in sql
    assert "@@ plainto_tsquery('simple'," in sql
    assert "coalesce(notification_events.notification_name," in sql
    assert "coalesce(notification_events.notification_oid," in sql
    assert "coalesce(notification_events.source_host," in sql
    assert "coalesce(notification_events.target_host," in sql
    assert "coalesce(CAST(notification_events.event_json AS TEXT)," in sql
    assert "linkDown router-1" in compiled.params.values()

    # All index/delete operations are clean no-ops on PostgreSQL.
    mock_session = MagicMock()
    adapter.index_event(
        mock_session,
        event_id=1,
        direction="received",
        notification_name="IF-MIB::linkDown",
        notification_oid="1.3.6.1.6.3.1.1.5.3",
        source_host="10.0.0.1",
        target_host="10.0.0.2",
        community="public",
        event_text='{"note": "test"}',
    )
    adapter.delete_by_event_id(mock_session, 1)
    adapter.delete_by_direction(mock_session, "received")
    adapter.delete_by_event_ids(mock_session, [1, 2, 3])
    adapter.delete_all(mock_session)
    mock_session.execute.assert_not_called()


def test_sqlite_fts5_adapter_end_to_end(isolated_db):
    adapter = SqliteFts5SearchAdapter()
    assert adapter.build_search_filter("") is None
    assert adapter.build_search_filter("   !!!") is None

    session_factory = isolated_db["session_factory"]
    now = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)

    with session_factory() as session:
        rows = [
            NotificationEvent(
                direction="received",
                pdu_type="trap",
                community="public",
                source_host="edge-router-1",
                notification_oid="1.3.6.1.6.3.1.1.5.3",
                notification_name="IF-MIB::linkDown",
                event_json={"marker": "alpha-uplink"},
                recorded_at=now,
            ),
            NotificationEvent(
                direction="received",
                pdu_type="trap",
                community="public",
                source_host="edge-router-2",
                notification_oid="1.3.6.1.6.3.1.1.5.4",
                notification_name="IF-MIB::linkUp",
                event_json={"marker": "beta-uplink"},
                recorded_at=now,
            ),
            NotificationEvent(
                direction="sent",
                pdu_type="inform",
                community="private",
                target_host="collector-9",
                notification_oid="1.3.6.1.6.3.1.1.5.5",
                notification_name="SNMPv2-MIB::authenticationFailure",
                event_json={"marker": "gamma-auth"},
                recorded_at=now,
            ),
        ]
        session.add_all(rows)
        session.flush()

        for row in rows:
            adapter.index_event(
                session,
                event_id=row.id,
                direction=row.direction,
                notification_name=row.notification_name or "",
                notification_oid=row.notification_oid or "",
                source_host=row.source_host or "",
                target_host=row.target_host or "",
                community=row.community or "",
                event_text=json.dumps(row.event_json, sort_keys=True),
                pdu_type=row.pdu_type,
            )
        session.commit()
        ids = [row.id for row in rows]

    with session_factory() as session:
        # Query via build_search_filter
        matched = session.scalars(
            select(NotificationEvent).where(adapter.build_search_filter("alpha-uplink"))
        ).all()
        assert [row.id for row in matched] == [ids[0]]

        # delete_by_event_id removes only that row from FTS
        adapter.delete_by_event_id(session, ids[0])
        session.commit()
        remaining_alpha = session.scalars(
            select(NotificationEvent).where(adapter.build_search_filter("alpha-uplink"))
        ).all()
        assert remaining_alpha == []

        # delete_by_direction removes remaining received rows, keeps sent
        adapter.delete_by_direction(session, "received")
        session.commit()
        received_fts = session.execute(
            text("SELECT COUNT(*) FROM notification_event_search WHERE direction = 'received'")
        ).scalar()
        sent_fts = session.execute(
            text("SELECT COUNT(*) FROM notification_event_search WHERE direction = 'sent'")
        ).scalar()
        assert received_fts == 0
        assert sent_fts == 1

        # Re-index first two rows and test delete_by_event_ids
        adapter.index_event(
            session,
            event_id=ids[0],
            direction="received",
            notification_name="IF-MIB::linkDown",
            notification_oid="1.3.6.1.6.3.1.1.5.3",
            source_host="edge-router-1",
            target_host="",
            community="public",
            event_text='{"marker": "alpha-uplink"}',
        )
        adapter.index_event(
            session,
            event_id=ids[1],
            direction="received",
            notification_name="IF-MIB::linkUp",
            notification_oid="1.3.6.1.6.3.1.1.5.4",
            source_host="edge-router-2",
            target_host="",
            community="public",
            event_text='{"marker": "beta-uplink"}',
        )
        session.commit()

        # Empty list is a safe no-op
        adapter.delete_by_event_ids(session, [])
        adapter.delete_by_event_ids(session, [ids[0], ids[1]])
        session.commit()
        total_after_ids = session.execute(
            text("SELECT COUNT(*) FROM notification_event_search")
        ).scalar()
        assert total_after_ids == 1

        # delete_all clears everything
        adapter.delete_all(session)
        session.commit()
        total_after_all = session.execute(
            text("SELECT COUNT(*) FROM notification_event_search")
        ).scalar()
        assert total_after_all == 0


def test_db_session_postgres_schema_and_sqlite_gating(monkeypatch):
    assert is_sqlite_url("sqlite:///tmp/test.db") is True
    assert is_postgres_url("sqlite:///tmp/test.db") is False
    assert is_postgres_url("postgresql+psycopg://u:p@host/db") is True
    assert is_sqlite_url("postgresql+psycopg://u:p@host/db") is False

    # SQLite gets check_same_thread=False; Postgres does not.
    assert _connect_args("sqlite:///tmp/test.db") == {"check_same_thread": False}
    assert _connect_args("postgresql+psycopg://u:p@host/db") == {}
    assert _connect_args("postgresql+psycopg://u:p@host/db", schema="trishul") == {
        "options": "-csearch_path=trishul,public"
    }

    monkeypatch.setenv("TRISHUL_DB_SCHEMA", "trishul_mod")
    assert _resolve_db_schema() == "trishul_mod"

    with pytest.raises(ValueError, match="Invalid TRISHUL_DB_SCHEMA"):
        _resolve_db_schema("bad;DROP TABLE users")

    # Verify connect listener executes SET search_path
    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_conn.cursor.return_value = mock_cursor
    listener = _make_postgres_schema_listener("trishul_mod")
    listener(mock_conn, None)
    mock_cursor.execute.assert_called_once_with('SET search_path TO "trishul_mod", public')
    mock_cursor.close.assert_called_once()


def test_state_store_increment_counter_compiles_for_postgres_and_runs_on_sqlite(isolated_db):
    pg_stmt = _build_increment_counter_stmt("postgresql", "stats.walks_executed", 3)
    pg_sql = str(pg_stmt.compile(dialect=postgresql.dialect()))
    assert "ON CONFLICT (key) DO UPDATE SET" in pg_sql
    assert "greatest(" in pg_sql.lower()
    assert "RETURNING" in pg_sql
    assert "'{}'::text[]" in pg_sql
    assert pg_sql.count("'{}'::text[]") == 2

    store = StateStore(isolated_db["session_factory"])
    assert store.increment_counter("stats.walks_executed", 2) == 2
    assert store.increment_counter("stats.walks_executed", 5) == 7
    assert store.increment_counter("stats.walks_executed", -10) == 0
    assert store.counter("stats.walks_executed") == 0


def test_alembic_env_validates_version_table_identifier(tmp_path, monkeypatch):
    backend_dir = Path(__file__).resolve().parents[3]
    alembic_cfg = Config(str(backend_dir / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    alembic_cfg.set_main_option("sqlalchemy.url", f"sqlite:///{tmp_path / 'alembic_test.db'}")
    alembic_cfg.attributes["use_existing_app_logging"] = True

    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("TRISHUL_DB_PATH", raising=False)
    monkeypatch.delenv("TRISHUL_DATA_DIR", raising=False)
    monkeypatch.delenv("TRISHUL_DB_SCHEMA", raising=False)
    monkeypatch.setenv("TRISHUL_ALEMBIC_VERSION_TABLE", "bad;DROP TABLE users")

    with pytest.raises(ValueError, match="Invalid TRISHUL_ALEMBIC_VERSION_TABLE identifier"):
        command.upgrade(alembic_cfg, "head")
