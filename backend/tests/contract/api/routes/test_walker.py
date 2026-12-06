from __future__ import annotations

import asyncio

import pytest
from fastapi import HTTPException

from app.core.deps import get_current_user

pytestmark = pytest.mark.contract


def _login_token() -> str:
    from app.api.routes import settings as settings_module

    return settings_module.login(
        settings_module.LoginBody(username="admin", password="admin123")
    )["token"]


def test_walk_route_delegates_request_flags_and_returns_service_payload(isolated_db, monkeypatch):
    import app.services.runtime as runtime_module
    from app.api.routes import walker as walker_module

    token = _login_token()
    runtime = object()
    calls: list[dict[str, object]] = []

    async def fake_execute(**kwargs):
        calls.append(kwargs)
        if kwargs["parse"]:
            return {
                "mode": "parsed",
                "count": 1,
                "data": [{"symbolic": "SNMPv2-MIB::sysName.0"}],
            }
        return {
            "mode": "raw",
            "json_format": kwargs["json_format"],
            "data": ["1.3.6.1.2.1.1.5.0 = demo-agent"],
        }

    monkeypatch.setattr(runtime_module, "get_runtime_service", lambda: runtime)
    monkeypatch.setattr(walker_module.walker_service, "execute", fake_execute)

    parsed = asyncio.run(
        walker_module.execute_walk(
            walker_module.WalkBody(
                target="127.0.0.1",
                port=1161,
                community="public",
                oid="1.3.6.1.2.1.1",
                parse=True,
                use_mibs=True,
            ),
            user=get_current_user(token),
        )
    )
    assert parsed["mode"] == "parsed"
    assert parsed["count"] == 1
    assert parsed["data"][0]["symbolic"] == "SNMPv2-MIB::sysName.0"

    raw = asyncio.run(
        walker_module.execute_walk(
            walker_module.WalkBody(
                target="127.0.0.1",
                port=1161,
                community="public",
                oid="SNMPv2-MIB::sysName",
                parse=False,
                use_mibs=False,
                json_format="grouped",
                bulk=False,
                max_repetitions=25,
            ),
            user=get_current_user(token),
        )
    )
    assert raw == {
        "mode": "raw",
        "json_format": "grouped",
        "data": ["1.3.6.1.2.1.1.5.0 = demo-agent"],
    }

    assert calls[0]["target"] == "127.0.0.1"
    assert calls[0]["parse"] is True
    assert calls[0]["use_mibs"] is True
    assert calls[0]["json_format"] == "flat"
    assert calls[0]["bulk"] is True
    assert calls[0]["max_repetitions"] == 10
    assert calls[0]["runtime_service"] is runtime
    assert calls[1]["oid"] == "SNMPv2-MIB::sysName"
    assert calls[1]["parse"] is False
    assert calls[1]["use_mibs"] is False
    assert calls[1]["json_format"] == "grouped"
    assert calls[1]["bulk"] is False
    assert calls[1]["max_repetitions"] == 25
    assert calls[1]["settings"] == isolated_db["settings"]


def test_walk_route_requires_auth_and_translates_service_errors(isolated_db, monkeypatch):
    import app.services.runtime as runtime_module
    from app.api.routes import walker as walker_module
    from app.services.walker_service import WalkerError

    del isolated_db

    with pytest.raises(HTTPException) as excinfo:
        asyncio.run(
            walker_module.execute_walk(
                walker_module.WalkBody(
                    target="127.0.0.1",
                    port=1161,
                    community="public",
                    oid="1.3.6.1.2.1.1",
                ),
                user=get_current_user(None),
            )
        )
    assert excinfo.value.status_code == 401

    async def fail_execute(**kwargs):
        del kwargs
        raise WalkerError("walk failed")

    monkeypatch.setattr(runtime_module, "get_runtime_service", lambda: object())
    monkeypatch.setattr(walker_module.walker_service, "execute", fail_execute)

    with pytest.raises(HTTPException) as excinfo:
        asyncio.run(
            walker_module.execute_walk(
                walker_module.WalkBody(
                    target="127.0.0.1",
                    port=1161,
                    community="public",
                    oid="1.3.6.1.2.1.1",
                ),
                user=get_current_user(_login_token()),
            )
        )
    assert excinfo.value.status_code == 400
    assert excinfo.value.detail == "walk failed"


def test_walk_route_validates_and_passes_timeout_retries_bulk_and_max_repetitions(
    isolated_db, monkeypatch
):
    import asyncio as _asyncio

    import app.services.runtime as runtime_module
    import pydantic
    from app.api.routes import walker as walker_module

    del isolated_db
    token = _login_token()
    calls: list[dict[str, object]] = []

    async def fake_execute(**kwargs):
        calls.append(kwargs)
        return {"mode": "raw", "count": 0, "data": []}

    monkeypatch.setattr(runtime_module, "get_runtime_service", lambda: object())
    monkeypatch.setattr(walker_module.walker_service, "execute", fake_execute)

    _asyncio.run(
        walker_module.execute_walk(
            walker_module.WalkBody(
                target="127.0.0.1",
                port=1161,
                community="public",
                oid="1.3.6.1.2.1.1",
            ),
            user=get_current_user(token),
        )
    )
    assert calls[0]["timeout_ms"] == 2000
    assert calls[0]["retries"] == 1
    assert calls[0]["bulk"] is True
    assert calls[0]["max_repetitions"] == 10

    _asyncio.run(
        walker_module.execute_walk(
            walker_module.WalkBody(
                target="127.0.0.1",
                port=1161,
                community="public",
                oid="1.3.6.1.2.1.1",
                timeout_ms=5000,
                retries=4,
                bulk=False,
                max_repetitions=50,
            ),
            user=get_current_user(token),
        )
    )
    assert calls[1]["timeout_ms"] == 5000
    assert calls[1]["retries"] == 4
    assert calls[1]["bulk"] is False
    assert calls[1]["max_repetitions"] == 50

    base = {
        "target": "127.0.0.1",
        "port": 1161,
        "community": "public",
        "oid": "1.3.6.1.2.1.1",
    }
    for overrides in (
        {"timeout_ms": 100},
        {"timeout_ms": 10001},
        {"retries": -1},
        {"retries": 6},
        {"max_repetitions": 0},
        {"max_repetitions": 51},
    ):
        with pytest.raises(pydantic.ValidationError):
            walker_module.WalkBody(**{**base, **overrides})


def test_walk_route_does_not_duplicate_stats_broadcast(isolated_db, monkeypatch):
    # walker_service.execute already broadcasts stats once; the route must not
    # emit a duplicate broadcast_stats call.
    import app.services.runtime as runtime_module
    from app.api.routes import walker as walker_module

    del isolated_db
    assert not hasattr(walker_module, "broadcast_stats")

    token = _login_token()

    async def fake_execute(**kwargs):
        del kwargs
        return {"mode": "raw", "count": 0, "data": []}

    monkeypatch.setattr(runtime_module, "get_runtime_service", lambda: object())
    monkeypatch.setattr(walker_module.walker_service, "execute", fake_execute)

    result = asyncio.run(
        walker_module.execute_walk(
            walker_module.WalkBody(
                target="127.0.0.1",
                port=1161,
                community="public",
                oid="1.3.6.1.2.1.1",
            ),
            user=get_current_user(token),
        )
    )
    assert result == {"mode": "raw", "count": 0, "data": []}
