from __future__ import annotations

import asyncio

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.core.deps import AppContainer, UserPrincipal, get_container, get_current_user, require_role
from app.core.events import EventBus, InProcessEventBus, get_event_bus, reset_event_bus

pytestmark = pytest.mark.contract


def test_dependency_override_authenticates_routes_without_local_session(isolated_db):
    from app.main import create_app

    del isolated_db

    app = create_app()
    custom_principal = UserPrincipal(id="sso-1", username="alice", roles=("operator",))

    with TestClient(app) as client:
        # Without override and without X-Auth-Token, protected routes reject with 401.
        for path in ("/api/mibs/status", "/api/simulator/status", "/api/traps/status", "/api/stats"):
            unauth = client.get(path)
            assert unauth.status_code == 401, f"Expected 401 on {path}, got {unauth.status_code}"

        # With dependency override, no X-Auth-Token or SQLite session is required.
        app.dependency_overrides[get_current_user] = lambda: custom_principal
        try:
            mibs_resp = client.get("/api/mibs/status")
            assert mibs_resp.status_code == 200
            assert "loaded" in mibs_resp.json()

            sim_resp = client.get("/api/simulator/status")
            assert sim_resp.status_code == 200
            assert "running" in sim_resp.json()

            traps_resp = client.get("/api/traps/status")
            assert traps_resp.status_code == 200
            assert "running" in traps_resp.json()

            stats_resp = client.get("/api/stats")
            assert stats_resp.status_code == 200
            assert isinstance(stats_resp.json(), dict)
        finally:
            app.dependency_overrides.clear()


def test_require_role_enforces_roles_via_dependency_override():
    app = FastAPI()

    @app.get("/admin-only")
    def admin_only(user: UserPrincipal = Depends(require_role("admin"))):
        return {"id": user.id, "username": user.username, "roles": list(user.roles)}

    with TestClient(app) as client:
        app.dependency_overrides[get_current_user] = lambda: UserPrincipal(
            id="viewer-1", username="bob", roles=("viewer",)
        )
        denied = client.get("/admin-only")
        assert denied.status_code == 403

        app.dependency_overrides[get_current_user] = lambda: UserPrincipal(
            id="admin-1", username="alice", roles=("admin",)
        )
        allowed = client.get("/admin-only")
        assert allowed.status_code == 200
        assert allowed.json() == {"id": "admin-1", "username": "alice", "roles": ["admin"]}


def test_lifespan_attaches_app_container_and_get_container_resolves(isolated_db):
    from app.main import create_app

    del isolated_db

    app = create_app()

    @app.get("/_test/container-check")
    def container_check(container: AppContainer = Depends(get_container)):
        return {
            "has_settings": container.settings is not None,
            "has_runtime": container.runtime_service is not None,
            "has_state_store": container.state_store is not None,
            "has_ws_manager": container.ws_manager is not None,
            "is_event_bus": isinstance(container.event_bus, EventBus),
            "same_as_app_state": container is app.state.container,
        }

    # Ensure the dynamically registered test route precedes any SPA catch-all route.
    app.router.routes.insert(0, app.router.routes.pop())

    with TestClient(app) as client:
        assert isinstance(app.state.container, AppContainer)
        assert isinstance(app.state.container.event_bus, InProcessEventBus)

        resp = client.get("/_test/container-check")
        assert resp.status_code == 200
        assert resp.json() == {
            "has_settings": True,
            "has_runtime": True,
            "has_state_store": True,
            "has_ws_manager": True,
            "is_event_bus": True,
            "same_as_app_state": True,
        }

    # Direct-call fallback (no Request object) still returns a valid AppContainer.
    fallback = get_container()
    assert isinstance(fallback, AppContainer)
    assert isinstance(fallback.event_bus, EventBus)


def test_in_process_event_bus_sync_async_unsubscribe_and_error_isolation():
    bus = InProcessEventBus()
    assert isinstance(bus, EventBus)

    received: list[tuple[str, dict[str, object]]] = []

    def failing_sync(payload: dict[str, object]) -> None:
        raise RuntimeError(f"sync boom: {payload}")

    def good_sync(payload: dict[str, object]) -> None:
        received.append(("sync", payload))

    async def failing_async(payload: dict[str, object]) -> None:
        await asyncio.sleep(0)
        raise ValueError(f"async boom: {payload}")

    async def good_async(payload: dict[str, object]) -> None:
        await asyncio.sleep(0)
        received.append(("async", payload))

    unsub_fail_sync = bus.subscribe("mib.bundle.activated", failing_sync)
    unsub_good_sync = bus.subscribe("mib.bundle.activated", good_sync)
    unsub_fail_async = bus.subscribe("mib.bundle.activated", failing_async)
    unsub_good_async = bus.subscribe("mib.bundle.activated", good_async)

    # Publishing from a synchronous context invokes sync and async handlers with error isolation.
    bus.publish("mib.bundle.activated", {"bundle_id": 1})
    assert ("sync", {"bundle_id": 1}) in received
    assert ("async", {"bundle_id": 1}) in received

    # Unsubscribe stops future deliveries and is idempotent.
    unsub_good_sync()
    unsub_good_sync()
    unsub_fail_sync()
    unsub_fail_async()

    received.clear()

    # Publishing inside an active asyncio event loop schedules async handlers cleanly.
    async def _run_in_loop() -> None:
        bus.publish("mib.bundle.activated", {"bundle_id": 2})
        await asyncio.sleep(0.05)

    asyncio.run(_run_in_loop())
    assert received == [("async", {"bundle_id": 2})]

    unsub_good_async()
    received.clear()
    bus.publish("mib.bundle.activated", {"bundle_id": 3})
    assert received == []

    # Singleton helpers return the same instance until reset.
    reset_event_bus()
    first = get_event_bus()
    second = get_event_bus()
    assert first is second
    reset_event_bus()
    third = get_event_bus()
    assert third is not first
