"""MibProvider protocol and in-process implementation for trishul-mib-manager."""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from app.services import browser_service, bundle_state

MIB_BUNDLE_ACTIVATED_TOPIC = "mib.bundle.activated"


@runtime_checkable
class MibProvider(Protocol):
    """Formal contract for reading the active MIB bundle, resolving symbols/OIDs, and listing traps."""

    def get_active_bundle(self) -> tuple[Any | None, int | None]:
        """Return ``(active_bundle, bundle_set_id)`` for the currently loaded MIB bundle."""
        ...

    def resolve(self, query: str) -> dict[str, Any] | None:
        """Resolve a symbolic name or numeric OID against the active bundle."""
        ...

    def get_trap_catalog(self) -> list[dict[str, Any]]:
        """Return all notification/trap definitions from the active bundle."""
        ...


class InProcessMibProvider:
    """Zero-overhead in-process MibProvider backed by ``bundle_state`` and ``browser_service``."""

    def get_active_bundle(self) -> tuple[Any | None, int | None]:
        return bundle_state.get_bundle_with_id()

    def resolve(self, query: str, *, mode: str = "numeric") -> dict[str, Any] | None:
        bundle, _bundle_set_id = bundle_state.get_bundle_with_id()
        if bundle is None:
            return None
        result = browser_service.resolve(query, mode=mode, bundle=bundle)
        if not result.get("resolved"):
            return None
        return result

    def get_trap_catalog(self) -> list[dict[str, Any]]:
        bundle, _bundle_set_id = bundle_state.get_bundle_with_id()
        payload = browser_service.get_trap_catalog(bundle=bundle)
        return list(payload.get("traps", []))
