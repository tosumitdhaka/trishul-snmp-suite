from __future__ import annotations

import asyncio
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit


def test_get_stats_prefers_runtime_configured_object_count(isolated_db, monkeypatch):
    import app.services.runtime as runtime_module
    from app.services import stats_service
    from app.services.history import EventHistoryService
    from app.services.state_store import StateStore

    class StubRuntime:
        def __init__(self) -> None:
            self.responder_status_calls = 0

        async def get_responder_status(self):
            self.responder_status_calls += 1
            return {
                "running": False,
                "configured_object_count": 5,
                "request_count": 7,
            }

    stub_runtime = StubRuntime()
    monkeypatch.setattr(runtime_module, "_runtime_service", stub_runtime, raising=False)
    monkeypatch.setattr(runtime_module, "get_runtime_service", lambda: stub_runtime)

    stats = asyncio.run(
        stats_service.get_stats(
            state=StateStore(isolated_db["session_factory"]),
            history_service=EventHistoryService(isolated_db["settings"]),
            runtime_service=stub_runtime,
        )
    )

    assert stub_runtime.responder_status_calls == 1
    assert stats["simulator"]["oids_loaded"] == 5
    assert stats["simulator"]["snmp_requests_served"] == 7
    assert stats["mibs"]["upload_count"] == 0
    assert "walker" in stats
    assert "mibs" in stats
    assert "runtime" not in stats


def test_get_stats_falls_back_to_active_bundle_object_count(isolated_db):
    from app.services import stats_service
    from app.services.bundle_state import set_bundle
    from app.services.history import EventHistoryService
    from app.services.state_store import StateStore

    class StubRuntime:
        async def get_responder_status(self):
            return {
                "running": False,
                "configured_object_count": None,
                "request_count": 0,
            }

    mock_bundle = MagicMock()
    mock_module = MagicMock()
    mock_module.objects = {"obj1": None, "obj2": None, "obj3": None}
    mock_bundle.modules = {"TEST-MIB": mock_module}
    set_bundle(mock_bundle)

    stats = asyncio.run(
        stats_service.get_stats(
            state=StateStore(isolated_db["session_factory"]),
            history_service=EventHistoryService(isolated_db["settings"]),
            runtime_service=StubRuntime(),
        )
    )

    assert stats["simulator"]["oids_loaded"] == 3
    assert stats["simulator"]["snmp_requests_served"] == 0


def test_get_stats_counts_uploaded_mib_sources(isolated_db):
    from app.services import stats_service
    from app.services.history import EventHistoryService
    from app.services.state_store import StateStore

    settings = isolated_db["settings"]
    upload_dir = settings.data_dir / "mibs" / "common"
    upload_dir.mkdir(parents=True, exist_ok=True)
    (upload_dir / "TEST-UPLOAD-MIB.mib").write_text(
        "TEST-UPLOAD-MIB DEFINITIONS ::= BEGIN\n"
        "testUpload OBJECT IDENTIFIER ::= { 1 3 6 1 4 1 99999 101 }\n"
        "END\n"
    )

    class StubRuntime:
        async def get_responder_status(self):
            return {
                "running": False,
                "configured_object_count": 0,
                "request_count": 0,
            }

    stats = asyncio.run(
        stats_service.get_stats(
            state=StateStore(isolated_db["session_factory"]),
            history_service=EventHistoryService(settings),
            runtime_service=StubRuntime(),
            settings=settings,
        )
    )

    assert stats["mibs"]["upload_count"] == 1


def test_reset_stats_clears_runtime_and_history(isolated_db):
    from app.services import stats_service
    from app.services.state_store import (
        StateStore,
        _MIB_RELOAD_COUNT_KEY,
        _WALK_OIDS_RETURNED_KEY,
        _WALKS_EXECUTED_KEY,
    )

    state = StateStore(isolated_db["session_factory"])
    state.increment_counter(_WALKS_EXECUTED_KEY, 3)
    state.increment_counter(_WALK_OIDS_RETURNED_KEY, 7)
    state.increment_counter(_MIB_RELOAD_COUNT_KEY, 2)

    class StubRuntime:
        def __init__(self) -> None:
            self.reset_calls = 0

        async def reset_responder_counters(self):
            self.reset_calls += 1
            return {"status": "reset"}

    class StubHistory:
        def __init__(self) -> None:
            self.clear_calls = 0

        def clear_events(self):
            self.clear_calls += 1
            return {"status": "cleared", "deleted": 4}

    runtime_service = StubRuntime()
    history_service = StubHistory()

    result = asyncio.run(
        stats_service.reset_stats(
            state=state,
            history_service=history_service,
            runtime_service=runtime_service,
        )
    )

    assert result == {"status": "reset"}
    assert state.counter(_WALKS_EXECUTED_KEY) == 0
    assert state.counter(_WALK_OIDS_RETURNED_KEY) == 0
    assert state.counter(_MIB_RELOAD_COUNT_KEY) == 0
    assert runtime_service.reset_calls == 1
    assert history_service.clear_calls == 1


def test_reset_stats_clears_recorded_received_events(isolated_db):
    """Reset Stats must empty the event store the traps page polls (RCV-03)."""
    from app.services import stats_service
    from app.services.history import EventHistoryService
    from app.services.state_store import StateStore

    history = EventHistoryService(isolated_db["settings"])
    history.record_event(direction="received", pdu_type="trap", event={"varbinds": []})
    history.record_event(direction="received", pdu_type="trap", event={"varbinds": []})

    assert history.count_by_direction()["received"] == 2

    class StubRuntime:
        async def reset_responder_counters(self):
            return {"status": "reset"}

    result = asyncio.run(
        stats_service.reset_stats(
            state=StateStore(isolated_db["session_factory"]),
            history_service=history,
            runtime_service=StubRuntime(),
        )
    )

    assert result == {"status": "reset"}
    assert history.count_by_direction()["received"] == 0
