"""MIB provider protocol and event topic constants for trishul-snmp-lab."""
from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

MIB_BUNDLE_ACTIVATED_TOPIC = "mib.bundle.activated"


@runtime_checkable
class MibProvider(Protocol):
    """Read-only MIB lookup contract consumed by SNMP Lab runtime and routes."""

    def get_active_bundle(self) -> tuple[Any | None, int | None]: ...

    def resolve(self, query: str) -> dict[str, Any] | None: ...

    def get_trap_catalog(self) -> list[dict[str, Any]]: ...
