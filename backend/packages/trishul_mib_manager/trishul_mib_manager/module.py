"""FastAPI module manifest and mounting helpers for trishul-mib-manager."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from fastapi import APIRouter, Depends, FastAPI

from app.api.routes import browser, bundles, mibs
from app.core.deps import get_current_user
from trishul_mib_manager.provider import (
    InProcessMibProvider,
    MIB_BUNDLE_ACTIVATED_TOPIC,
)


@dataclass(frozen=True)
class MibManagerModule:
    """Declarative manifest describing the embeddable MIB Manager module."""

    id: str = "mib-manager"
    name: str = "MIB Manager"
    version: str = "0.1.0"
    api_prefix: str = "/api/apps/mib-manager"
    ws_topics: tuple[str, ...] = (MIB_BUNDLE_ACTIVATED_TOPIC,)


MIB_MANAGER_MODULE = MibManagerModule()


def create_mib_manager_router(
    *,
    auth_dependency: Callable[..., Any] | None = None,
    prefix: str = "",
) -> APIRouter:
    """Build an APIRouter exposing MIB, Bundle, and Browser routes for any host FastAPI app."""
    dependencies = [Depends(auth_dependency)] if auth_dependency is not None else None
    router = APIRouter(prefix=prefix, dependencies=dependencies)
    router.include_router(mibs.router, tags=["mib-manager"])
    router.include_router(browser.router, tags=["mib-manager"])
    router.include_router(bundles.router, tags=["mib-manager"])
    return router


def mount_mib_manager(
    app: FastAPI,
    *,
    prefix: str = "/api/apps/mib-manager",
    auth_dependency: Callable[..., Any] | None = None,
) -> InProcessMibProvider:
    """Mount the MIB Manager router onto ``app`` and return an in-process ``MibProvider``."""
    if auth_dependency is not None:
        app.dependency_overrides[get_current_user] = auth_dependency

    app.include_router(create_mib_manager_router(prefix=prefix))

    provider = InProcessMibProvider()
    app.state.mib_provider = provider
    app.state.mib_manager_module = MibManagerModule(api_prefix=prefix)
    return provider
