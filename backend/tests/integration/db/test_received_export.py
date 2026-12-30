from datetime import datetime, timezone

import pytest
from sqlalchemy import delete, insert

pytestmark = pytest.mark.integration


def test_received_export_has_one_snapshot_across_batches_and_above_10000(isolated_db):
    from app.models import NotificationEvent
    from app.services.history import EventHistoryService

    factory = isolated_db["session_factory"]
    row = {"direction": "received", "pdu_type": "trap", "event_json": {},
           "recorded_at": datetime.now(timezone.utc)}
    with factory.begin() as session:
        session.execute(insert(NotificationEvent), [{**row, "id": i} for i in range(1, 10004)])
    batches = EventHistoryService(isolated_db["settings"]).received_snapshot()
    ids = [r["id"] for r in next(batches)]
    assert ids == list(range(10003, 9803, -1))
    # Delete one yet-unread row and insert a newer row while the read is open.
    with factory.begin() as session:
        session.execute(delete(NotificationEvent).where(NotificationEvent.id == 10))
        session.execute(insert(NotificationEvent), [{**row, "id": 10004}])
    ids.extend(row["id"] for batch in batches for row in batch)
    assert ids == list(range(10003, 0, -1))


def test_abandoned_export_releases_db_connection(isolated_db):
    from sqlalchemy import event
    from app.models import NotificationEvent
    from app.services.history import EventHistoryService
    from app.services.state_store import get_state_store
    from app.services.traps_service import export_received_json

    with isolated_db["session_factory"].begin() as session:
        session.execute(insert(NotificationEvent), [
            {"direction": "received", "pdu_type": "trap", "event_json": {}} for _ in range(201)
        ])
    state = get_state_store()
    state.snapshot()
    history = EventHistoryService(isolated_db["settings"])
    engine = isolated_db["engine"]
    held = set()
    def checkout(conn, *_):
        held.add(id(conn))
    def checkin(conn, *_):
        held.discard(id(conn))
    event.listen(engine, "checkout", checkout)
    event.listen(engine, "checkin", checkin)
    stream = export_received_json(state=state, history_service=history)
    try:
        assert next(stream) == "["
        assert next(stream).startswith("{")
        assert held
        stream.close()
        assert not held
    finally:
        stream.close()
        event.remove(engine, "checkout", checkout)
        event.remove(engine, "checkin", checkin)
