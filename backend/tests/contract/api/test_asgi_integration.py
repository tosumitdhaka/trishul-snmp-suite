from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from starlette.websockets import WebSocketDisconnect

pytestmark = pytest.mark.contract


def test_asgi_security_headers_sqlite_pragmas_and_indexes(isolated_db):
    from app.main import create_app

    engine = isolated_db["engine"]
    with engine.connect() as conn:
        journal_mode = str(conn.execute(text("PRAGMA journal_mode")).scalar_one()).lower()
        foreign_keys = int(conn.execute(text("PRAGMA foreign_keys")).scalar_one())
        indexes = {
            row[0]
            for row in conn.execute(
                text("SELECT name FROM sqlite_master WHERE type = 'index'")
            ).fetchall()
        }

    assert journal_mode == "wal"
    assert foreign_keys == 1
    assert {
        "ix_notification_events_dir_recorded_id",
        "ix_bundle_sets_is_active",
        "ix_compile_runs_status_id",
        "ix_auth_sessions_last_seen_at",
    } <= indexes

    app = create_app()
    with TestClient(app) as client:
        response = client.get("/api/healthz/ui")
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["x-frame-options"] == "DENY"
        assert response.headers["referrer-policy"] == "strict-origin-when-cross-origin"


def test_asgi_auth_websocket_lifecycle_and_origin_enforcement(isolated_db, monkeypatch):
    from app.main import create_app

    monkeypatch.setenv("TRISHUL_LOGIN_RATE_LIMIT_MAX_ATTEMPTS", "3")
    app = create_app()

    with TestClient(app) as client:
        # Invalid WS token receives explicit 4001 close code (accept-before-close).
        with client.websocket_connect(
            "/api/ws",
            subprotocols=["trishul-auth", "invalid-token"],
        ) as ws:
            assert ws.accepted_subprotocol == "trishul-auth"
            with pytest.raises(WebSocketDisconnect) as excinfo:
                ws.receive_text()
            assert excinfo.value.code == 4001

        # Disallowed Origin is rejected with 1008.
        with pytest.raises(WebSocketDisconnect) as origin_exc:
            with client.websocket_connect(
                "/api/ws",
                subprotocols=["trishul-auth", "invalid-token"],
                headers={"origin": "https://attacker.example"},
            ):
                pass
        assert origin_exc.value.code == 1008

        # Login via ASGI returns token.
        login_resp = client.post(
            "/api/settings/login",
            json={"username": "admin", "password": "admin123"},
        )
        assert login_resp.status_code == 200
        token = login_resp.json()["token"]
        assert len(token) >= 40

        # Query-string ?token= fallback is rejected with 4001.
        with client.websocket_connect(
            f"/api/ws?token={token}",
            headers={"origin": "http://localhost:8000"},
        ) as ws:
            with pytest.raises(WebSocketDisconnect) as query_exc:
                ws.receive_text()
            assert query_exc.value.code == 4001

        # Valid WS connection via Sec-WebSocket-Protocol receives initial full_state and answers ping with pong.
        with client.websocket_connect(
            "/api/ws",
            subprotocols=["trishul-auth", token],
            headers={"origin": "http://localhost:8000"},
        ) as ws:
            assert ws.accepted_subprotocol == "trishul-auth"
            initial = ws.receive_json()
            assert initial["type"] == "full_state"
            ws.send_text("ping")
            assert ws.receive_text() == "pong"

        # SSRF remote source is rejected with 400.
        ssrf_resp = client.post(
            "/api/settings/app",
            headers={"X-Auth-Token": token},
            json={
                "auto_start_simulator": False,
                "auto_start_trap_receiver": False,
                "session_timeout": 3600,
                "mib_auto_fetch": True,
                "mib_remote_sources": ["http://169.254.169.254/latest/meta-data/@mib@"],
            },
        )
        assert ssrf_resp.status_code == 400

        # Invalid dependency name is rejected with 400.
        dep_resp = client.post(
            "/api/mibs/fetch-dependencies",
            headers={"X-Auth-Token": token},
            json={"dependencies": ["../etc/passwd"], "reload_after_fetch": False},
        )
        assert dep_resp.status_code == 400

        # Batch upload exceeding configured file limit returns 413.
        from app.api.routes.mibs import MAX_UPLOAD_FILE_COUNT

        too_many_files = [
            ("files", (f"M{i}.mib", b"M DEFINITIONS ::= BEGIN END\n", "text/plain"))
            for i in range(MAX_UPLOAD_FILE_COUNT + 1)
        ]
        batch_resp = client.post(
            "/api/mibs/validate-batch",
            headers={"X-Auth-Token": token},
            files=too_many_files,
        )
        assert batch_resp.status_code == 413

        # Logout invalidates token.
        logout_resp = client.post(
            "/api/settings/logout",
            headers={"X-Auth-Token": token},
        )
        assert logout_resp.status_code == 200
        assert logout_resp.json() == {"status": "logged_out"}

        check_resp = client.get(
            "/api/settings/check",
            headers={"X-Auth-Token": token},
        )
        assert check_resp.status_code == 401


def test_trap_export_serves_authenticated_json_snapshot(isolated_db):
    from app.main import create_app
    from app.services.history import EventHistoryService

    history = EventHistoryService(isolated_db["settings"])
    for direction in ("received", "sent"):
        history.record_event(direction=direction, pdu_type="trap", community="fixture-only", event={})
    with TestClient(create_app()) as client:
        assert client.get("/api/traps/export").status_code == 401
        token = client.post("/api/settings/login", json={"username": "admin", "password": "admin123"}).json()["token"]
        headers = {"X-Auth-Token": token}
        export = client.get("/api/traps/export", headers=headers)
        assert export.status_code == 200
        assert export.headers["cache-control"] == "no-store"
        rows = export.json()
        assert len(rows) == 1
        assert rows == client.get("/api/traps", headers=headers).json()["data"]
        assert "fixture-only" not in export.text


def test_trap_window_and_guarded_delete_on_reused_sqlite_id(isolated_db):
    from datetime import datetime
    from app.main import create_app
    from app.services.history import EventHistoryService

    history = EventHistoryService(isolated_db["settings"])
    def record(us):
        return history.record_event(direction="received", pdu_type="trap", event={},
                                    recorded_at=datetime(2026, 12, 1, 12, 30, 0, us))
    original = record(101)
    with TestClient(create_app()) as client:
        token = client.post("/api/settings/login", json={"username": "admin", "password": "admin123"}).json()["token"]
        headers = {"X-Auth-Token": token}
        def remove(event):
            return client.delete(f"/api/traps/{event['event_id']}", params={"expected_at": event["recorded_at"]},
                                 headers=headers)
        assert remove(original).status_code == 200
        replacement = record(102)
        assert replacement["event_id"] == original["event_id"]
        assert remove(original).status_code == 409
        assert client.get("/api/traps?limit=250", headers=headers).json()["data"][0]["timestamp"] == replacement["recorded_at"]
        assert client.get("/api/traps?limit=251", headers=headers).status_code == 422
        assert remove(replacement).status_code == 200
