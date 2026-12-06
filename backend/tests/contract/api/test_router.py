from __future__ import annotations

import pytest

pytestmark = pytest.mark.contract


def _collect_route_paths(routes, prefix: str = "") -> set[str]:
    paths: set[str] = set()
    for route in routes:
        path = getattr(route, "path", None)
        if isinstance(path, str):
            paths.add(prefix + path)
        original_router = getattr(route, "original_router", None)
        if original_router is not None:
            include_context = getattr(route, "include_context", None)
            sub_prefix = prefix + (getattr(include_context, "prefix", "") or "")
            paths.update(_collect_route_paths(original_router.routes, sub_prefix))
    return paths


def test_create_app_registers_current_api_routes(isolated_db):
    from app.main import create_app

    del isolated_db

    route_paths = {
        path for path in _collect_route_paths(create_app().routes) if path.startswith("/api")
    }
    assert {
        "/api/meta",
        "/api/health",
        "/api/settings/login",
        "/api/settings/app",
        "/api/stats",
        "/api/simulator/status",
        "/api/simulator/logs",
        "/api/walk/execute",
        "/api/traps/send",
        "/api/mibs/status",
        "/api/mibs/export",
        "/api/mibs/delete-batch",
        "/api/mibs/browse/modules",
        "/api/healthz/ui",
        "/api/ws",
    } <= route_paths

    assert {path.split("/", 3)[2] for path in route_paths} == {
        "meta",
        "health",
        "settings",
        "stats",
        "simulator",
        "walk",
        "traps",
        "mibs",
        "bundles",
        "healthz",
        "ws",
    }
    assert {
        path for path in route_paths if path.startswith("/api/healthz/")
    } == {"/api/healthz/ui"}
