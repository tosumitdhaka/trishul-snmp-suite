"""Mountable FastAPI module manifest and wiring for SNMP Lab."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from fastapi import APIRouter, FastAPI

from app.api.routes import simulator, traps, walker
from app.core.deps import get_current_user
from app.services.runtime import get_runtime_service
from trishul_snmp_lab.provider import MIB_BUNDLE_ACTIVATED_TOPIC, MibProvider


@dataclass(frozen=True)
class SnmpLabModule:
    """Declarative manifest for the SNMP Lab mountable module."""

    id: str = "snmp-lab"
    name: str = "SNMP Lab"
    version: str = "0.1.0"
    api_prefix: str = "/api/apps/snmp-lab"
    ws_topics: tuple[str, ...] = ("snmp.traps", "snmp.stats", "snmp.simulator_log")
    subscribes: tuple[str, ...] = (MIB_BUNDLE_ACTIVATED_TOPIC,)


def create_snmp_lab_router(*, prefix: str = "") -> APIRouter:
    """Build an APIRouter exposing /simulator/*, /walk/*, and /traps/* endpoints."""
    router = APIRouter(prefix=prefix)
    router.include_router(simulator.router, tags=["snmp-lab"])
    router.include_router(walker.router, tags=["snmp-lab"])
    router.include_router(traps.router, tags=["snmp-lab"])
    return router


def mount_snmp_lab(
    app: FastAPI,
    *,
    prefix: str = "/api/apps/snmp-lab",
    auth_dependency: Callable[..., Any] | None = None,
    mib_provider: MibProvider | None = None,
    event_bus: Any = None,
) -> SnmpLabModule:
    """Mount SNMP Lab routes and wire optional auth, MIB provider, and event bus."""
    router = create_snmp_lab_router(prefix=prefix)
    app.include_router(router)

    if auth_dependency is not None:
        app.dependency_overrides[get_current_user] = auth_dependency

    runtime_service = get_runtime_service()
    if mib_provider is not None:
        runtime_service.set_mib_provider(mib_provider)

    if event_bus is not None:
        event_bus.subscribe(MIB_BUNDLE_ACTIVATED_TOPIC, runtime_service.on_bundle_activated)

    return SnmpLabModule(api_prefix=prefix)
