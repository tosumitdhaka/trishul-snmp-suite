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
