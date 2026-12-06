"""External-host embedding smoke test simulating trishul-fcaps-core."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

BACKEND_ROOT = Path(__file__).resolve().parents[3]
for _pkg in ("trishul_mib_manager", "trishul_snmp_lab"):
    _pkg_path = BACKEND_ROOT / "packages" / _pkg
    if str(_pkg_path) not in sys.path:
        sys.path.insert(0, str(_pkg_path))

from app.core.deps import UserPrincipal  # noqa: E402
from app.core.events import InProcessEventBus  # noqa: E402
from app.services.runtime import get_runtime_service, reset_runtime_service  # noqa: E402
from trishul_mib_manager import (  # noqa: E402
    InProcessMibProvider,
    MIB_BUNDLE_ACTIVATED_TOPIC,
    mount_mib_manager,
)
from trishul_snmp_lab import SnmpLabModule, mount_snmp_lab  # noqa: E402

pytestmark = pytest.mark.contract


def test_external_host_mounts_both_modules_with_sso_and_shared_event_bus(isolated_db):
    """Mount both internal packages into a clean FastAPI host without create_app()."""
    del isolated_db

    reset_runtime_service()
    host_app = FastAPI(title="trishul-fcaps-core (simulated host)")
    sso_principal = UserPrincipal(
        id="fcaps-sso-42",
        username="netops",
        roles=("operator",),
    )
    event_bus = InProcessEventBus()

    runtime_service = get_runtime_service()
    received_events: list[dict[str, Any]] = []
    original_on_bundle_activated = runtime_service.on_bundle_activated

    def _spy_on_bundle_activated(payload: dict[str, Any]) -> None:
        received_events.append(payload)
        original_on_bundle_activated(payload)

    runtime_service.on_bundle_activated = _spy_on_bundle_activated  # type: ignore[method-assign]
    fake_pool = SimpleNamespace(_bundle=object())
    runtime_service._client_pool = fake_pool

    try:
        mib_provider = mount_mib_manager(
            host_app,
            prefix="/api/apps/mib-manager",
            auth_dependency=lambda: sso_principal,
        )
        snmp_manifest = mount_snmp_lab(
            host_app,
            prefix="/api/apps/snmp-lab",
            auth_dependency=lambda: sso_principal,
            mib_provider=mib_provider,
            event_bus=event_bus,
        )

        assert isinstance(mib_provider, InProcessMibProvider)
        assert isinstance(snmp_manifest, SnmpLabModule)
        assert runtime_service._mib_provider is mib_provider

        with TestClient(host_app) as client:
            for path, expected_key in (
                ("/api/apps/mib-manager/mibs/status", "loaded"),
                ("/api/apps/mib-manager/bundles", "bundles"),
                ("/api/apps/snmp-lab/simulator/status", "running"),
                ("/api/apps/snmp-lab/traps/status", "running"),
            ):
                response = client.get(path)
                assert response.status_code == 200, f"{path} returned {response.status_code}: {response.text}"
                assert expected_key in response.json()

        payload = {"bundle_set_id": 77, "label": "fcaps-bundle-77"}
        event_bus.publish(MIB_BUNDLE_ACTIVATED_TOPIC, payload)

        assert received_events == [payload]
        assert runtime_service._active_bundle_metadata is not None
        assert runtime_service._active_bundle_metadata["id"] == 77
        assert fake_pool._bundle is None
    finally:
        reset_runtime_service()
