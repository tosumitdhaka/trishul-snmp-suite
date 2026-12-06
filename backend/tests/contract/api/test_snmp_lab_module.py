from __future__ import annotations

import ast
import sys
import tomllib
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

BACKEND_ROOT = Path(__file__).resolve().parents[3]
SNMP_LAB_PKG_ROOT = BACKEND_ROOT / "packages" / "trishul_snmp_lab"
if str(SNMP_LAB_PKG_ROOT) not in sys.path:
    sys.path.insert(0, str(SNMP_LAB_PKG_ROOT))

from app.core.deps import UserPrincipal
from app.core.events import InProcessEventBus
from app.services.runtime import get_runtime_service, reset_runtime_service
from trishul_snmp_lab import (
    MIB_BUNDLE_ACTIVATED_TOPIC,
    MibProvider,
    SnmpLabModule,
    mount_snmp_lab,
)

pytestmark = pytest.mark.contract


class _StubMibProvider:
    def __init__(self, bundle: Any = None, bundle_set_id: int | None = 42) -> None:
        self._bundle = bundle
        self._bundle_set_id = bundle_set_id
        self.calls = 0

    def get_active_bundle(self) -> tuple[Any | None, int | None]:
        self.calls += 1
        return self._bundle, self._bundle_set_id

    def resolve(self, query: str) -> dict[str, Any] | None:
        return {"query": query, "oid": "1.3.6.1.2.1.1.1.0", "resolved": True}

    def get_trap_catalog(self) -> list[dict[str, Any]]:
        return [{"name": "coldStart", "oid": "1.3.6.1.6.3.1.1.5.1"}]


def test_mount_snmp_lab_in_minimal_host_app_with_stub_provider_and_event_bus(isolated_db):
    del isolated_db

    reset_runtime_service()
    host_app = FastAPI(title="Minimal Host App")
    principal = UserPrincipal(id="ext-42", username="lab-operator", roles=("operator",))
    stub_bundle = SimpleNamespace(source="<in-memory-stub>")
    stub_provider = _StubMibProvider(bundle=stub_bundle, bundle_set_id=42)
    event_bus = InProcessEventBus()

    assert isinstance(stub_provider, MibProvider)

    try:
        manifest = mount_snmp_lab(
            host_app,
            prefix="/api/apps/snmp-lab",
            auth_dependency=lambda: principal,
            mib_provider=stub_provider,
            event_bus=event_bus,
        )

        assert isinstance(manifest, SnmpLabModule)
        assert manifest.id == "snmp-lab"
        assert manifest.name == "SNMP Lab"
        assert manifest.version == "0.1.0"
        assert manifest.api_prefix == "/api/apps/snmp-lab"
        assert manifest.ws_topics == ("snmp.traps", "snmp.stats", "snmp.simulator_log")
        assert manifest.subscribes == (MIB_BUNDLE_ACTIVATED_TOPIC,)

        runtime = get_runtime_service()
        loaded_bundle, identity = runtime._load_active_bundle()
        assert loaded_bundle is stub_bundle
        assert identity is not None
        assert identity["id"] == 42
        assert stub_provider.calls >= 1

        with TestClient(host_app) as client:
            sim_resp = client.get("/api/apps/snmp-lab/simulator/status")
            assert sim_resp.status_code == 200
            sim_payload = sim_resp.json()
            assert "running" in sim_payload

            traps_resp = client.get("/api/apps/snmp-lab/traps/status")
            assert traps_resp.status_code == 200
            traps_payload = traps_resp.json()
            assert "running" in traps_payload
    finally:
        reset_runtime_service()


def test_event_bus_bundle_activated_triggers_runtime_handler_and_clears_stale_pool(isolated_db):
    del isolated_db

    reset_runtime_service()
    host_app = FastAPI(title="EventBus Host App")
    principal = UserPrincipal(id="ext-99", username="event-tester", roles=("operator",))
    stub_provider = _StubMibProvider(bundle=None, bundle_set_id=None)
    event_bus = InProcessEventBus()

    received: list[dict[str, Any]] = []
    runtime = get_runtime_service()
    original_handler = runtime.on_bundle_activated

    def _spy_handler(payload: dict[str, Any]) -> None:
        received.append(payload)
        original_handler(payload)

    runtime.on_bundle_activated = _spy_handler  # type: ignore[method-assign]
    fake_pool = SimpleNamespace(_bundle=object())
    runtime._client_pool = fake_pool

    try:
        mount_snmp_lab(
            host_app,
            prefix="/api/apps/snmp-lab",
            auth_dependency=lambda: principal,
            mib_provider=stub_provider,
            event_bus=event_bus,
        )

        event_bus.publish(MIB_BUNDLE_ACTIVATED_TOPIC, {"bundle_set_id": 99})

        assert received == [{"bundle_set_id": 99}]
        assert runtime._active_bundle_metadata is not None
        assert runtime._active_bundle_metadata["id"] == 99
        assert fake_pool._bundle is None
    finally:
        reset_runtime_service()


def test_trishul_snmp_lab_ast_import_boundaries_and_pyproject_dependencies():
    forbidden_modules = {
        "bundles",
        "mib_sources",
        "mib_mutations",
        "browser_service",
        "trishul_mib_manager",
        "session",
    }

    py_files = sorted(SNMP_LAB_PKG_ROOT.rglob("*.py"))
    assert py_files, f"No Python files found under {SNMP_LAB_PKG_ROOT}"

    violations: list[str] = []
    for py_file in py_files:
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    parts = set(alias.name.split("."))
                    bad = parts & forbidden_modules
                    if bad:
                        violations.append(f"{py_file.name}:{node.lineno} imports {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                module_parts = set((node.module or "").split("."))
                bad_mod = module_parts & forbidden_modules
                if bad_mod:
                    violations.append(f"{py_file.name}:{node.lineno} imports from {node.module}")
                for alias in node.names:
                    if alias.name in forbidden_modules:
                        violations.append(
                            f"{py_file.name}:{node.lineno} imports {alias.name} from {node.module}"
                        )

    assert violations == [], f"Forbidden imports detected in trishul_snmp_lab: {violations}"

    pyproject_path = SNMP_LAB_PKG_ROOT / "pyproject.toml"
    pyproject = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    project = pyproject["project"]
    assert project["name"] == "trishul-snmp-lab"
    assert project["version"] == "0.1.0"
    deps = project["dependencies"]
    assert "trishul-snmp==0.7.2" in deps
    assert not any("trishul-smi" in dep.lower() for dep in deps)
    assert not any("trishul-mib-manager" in dep.lower() for dep in deps)
