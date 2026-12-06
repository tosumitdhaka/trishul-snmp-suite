"""Contract and boundary tests for the embeddable trishul-mib-manager package."""

from __future__ import annotations

import ast
import sys
import tomllib
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.deps import UserPrincipal
from app.core.events import get_event_bus

PACKAGE_ROOT = Path(__file__).resolve().parents[3] / "packages" / "trishul_mib_manager"
if str(PACKAGE_ROOT) not in sys.path:
    sys.path.insert(0, str(PACKAGE_ROOT))

from trishul_mib_manager import (  # noqa: E402
    InProcessMibProvider,
    MIB_BUNDLE_ACTIVATED_TOPIC,
    MIB_MANAGER_MODULE,
    MibManagerModule,
    MibProvider,
    mount_mib_manager,
)

pytestmark = pytest.mark.contract


def test_mount_mib_manager_in_minimal_host_app_with_custom_auth(isolated_db):
    del isolated_db

    # 1. Without an auth override or X-Auth-Token, mounted routes reject with 401.
    unauth_app = FastAPI()
    mount_mib_manager(unauth_app, prefix="/api/apps/mib-manager")
    with TestClient(unauth_app) as client:
        for path in (
            "/api/apps/mib-manager/mibs/status",
            "/api/apps/mib-manager/bundles",
        ):
            resp = client.get(path)
            assert resp.status_code == 401, f"Expected 401 for {path}, got {resp.status_code}"

    # 2. With an injected FCAPS UserPrincipal, routes serve 200 OK cleanly.
    host_app = FastAPI()
    principal = UserPrincipal(id="fcaps-1", username="operator", roles=("operator",))
    provider = mount_mib_manager(
        host_app,
        prefix="/api/apps/mib-manager",
        auth_dependency=lambda: principal,
    )

    assert isinstance(provider, InProcessMibProvider)
    assert isinstance(provider, MibProvider)
    assert host_app.state.mib_provider is provider
    assert host_app.state.mib_manager_module == MibManagerModule(
        id="mib-manager",
        name="MIB Manager",
        version="0.1.0",
        api_prefix="/api/apps/mib-manager",
        ws_topics=(MIB_BUNDLE_ACTIVATED_TOPIC,),
    )
    assert MIB_MANAGER_MODULE == MibManagerModule()

    with TestClient(host_app) as client:
        status_resp = client.get("/api/apps/mib-manager/mibs/status")
        assert status_resp.status_code == 200
        assert "loaded" in status_resp.json()

        bundles_resp = client.get("/api/apps/mib-manager/bundles")
        assert bundles_resp.status_code == 200
        assert "bundles" in bundles_resp.json()

        browse_resp = client.get("/api/apps/mib-manager/mibs/browse/modules")
        assert browse_resp.status_code == 200
        assert "modules" in browse_resp.json()


def test_activate_bundle_publishes_event_and_updates_in_process_provider(isolated_db):
    from app.services.bundles import BundleCompileRequest, BundleService

    received: list[dict[str, object]] = []
    unsubscribe = get_event_bus().subscribe(MIB_BUNDLE_ACTIVATED_TOPIC, received.append)
    try:
        service = BundleService(isolated_db["settings"])
        compiled = service.compile_bundle(
            BundleCompileRequest(mib_names=["IF-MIB", "SNMPv2-MIB"], activate=False)
        )
        bundle_id = int(compiled["bundle"]["id"])

        service.activate_bundle(bundle_id)
    finally:
        unsubscribe()

    assert len(received) == 1
    event = received[0]
    assert event["bundle_set_id"] == bundle_id
    assert event["label"] == compiled["bundle"]["label"]
    assert event["storage_path"]

    provider = InProcessMibProvider()
    active_bundle, active_id = provider.get_active_bundle()
    assert active_bundle is not None
    assert active_id == bundle_id

    resolved = provider.resolve("SNMPv2-MIB::sysDescr")
    assert resolved is not None
    assert resolved["resolved"] is True
    assert resolved["output"] == "1.3.6.1.2.1.1.1"

    traps = provider.get_trap_catalog()
    assert isinstance(traps, list)
    assert any(t["name"] == "linkDown" for t in traps)


def test_mib_manager_package_has_zero_forbidden_imports():
    forbidden = {
        "runtime",
        "simulator_service",
        "walker_service",
        "traps_service",
        "trishul_snmp_lab",
        "session",
    }

    py_files = sorted(PACKAGE_ROOT.rglob("*.py"))
    assert len(py_files) >= 3, f"Expected package .py files under {PACKAGE_ROOT}"

    violations: list[str] = []
    for py_file in py_files:
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    parts = set(alias.name.split("."))
                    hit = parts & forbidden
                    if hit:
                        violations.append(f"{py_file.name}: import {alias.name} ({sorted(hit)})")
            elif isinstance(node, ast.ImportFrom):
                module_parts = set((node.module or "").split("."))
                imported_names = {alias.name for alias in node.names}
                hit = (module_parts | imported_names) & forbidden
                if hit:
                    violations.append(
                        f"{py_file.name}: from {node.module} import {', '.join(sorted(imported_names))} ({sorted(hit)})"
                    )

    assert violations == [], f"Forbidden imports detected in trishul_mib_manager: {violations}"


def test_pyproject_declares_expected_metadata_and_no_snmp_dependencies():
    pyproject_path = PACKAGE_ROOT / "pyproject.toml"
    data = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    project = data["project"]
    assert project["name"] == "trishul-mib-manager"
    assert project["version"] == "0.1.0"

    deps = [dep.lower() for dep in project["dependencies"]]
    assert "trishul-smi==0.6.0" in deps
    assert any(dep.startswith("fastapi") for dep in deps)
    assert any(dep.startswith("sqlalchemy") for dep in deps)
    assert any(dep.startswith("pydantic") for dep in deps)
    assert not any("trishul-snmp" in dep for dep in deps)
