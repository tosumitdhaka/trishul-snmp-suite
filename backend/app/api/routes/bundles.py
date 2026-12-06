"""Bundle lifecycle routes: list, detail, diff, and activate (rollback)."""
from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.params import Query as _QueryParam

from app.core.deps import UserPrincipal, get_current_user
from app.services.bundles import BundleService, BundleServiceError
from app.services.realtime import broadcast_mibs, broadcast_stats


def _ctx() -> tuple[Any, Any, BundleService]:
    from app.core.config import get_settings
    from app.services.state_store import get_state_store

    settings = get_settings()
    return settings, get_state_store(), BundleService(settings)


def _not_found(exc: BundleServiceError) -> None:
    raise HTTPException(status_code=404, detail=str(exc)) from exc


router = APIRouter()


@router.get("/bundles")
def list_bundles(
    user: UserPrincipal = Depends(get_current_user),
) -> dict[str, Any]:
    """List bundle sets with lifecycle metadata."""
    del user
    _settings, _state, bundle_service = _ctx()
    state = bundle_service.list_state()
    return {
        "bundles": state["bundles"],
        "active_bundle_id": state["active_bundle_id"],
        "previous_active_bundle_id": state["previous_active_bundle_id"],
        "active_pointer": state["active_pointer"],
    }


@router.get("/bundles/{bundle_set_id}")
def get_bundle_detail(
    bundle_set_id: int,
    user: UserPrincipal = Depends(get_current_user),
) -> dict[str, Any]:
    """Fetch a bundle set's detail (modules, manifest, compile runs)."""
    del user
    _settings, _state, bundle_service = _ctx()
    try:
        return bundle_service.get_bundle(bundle_set_id)
    except BundleServiceError as exc:
        _not_found(exc)


@router.get("/bundles/{bundle_set_id}/diff")
def diff_bundle(
    bundle_set_id: int,
    against: int | None = Query(default=None),
    user: UserPrincipal = Depends(get_current_user),
) -> dict[str, Any]:
    """Diff a bundle set against the active bundle (or an explicit pair).

    Identical ``content_hash`` values short-circuit to ``{identical: true}``
    with no per-module comparison.
    """
    del user
    _settings, _state, bundle_service = _ctx()
    if isinstance(against, _QueryParam):
        # Direct-call contract tests invoke this route as a plain function
        # (no ASGI dependency injection), so omitting `against` leaves the
        # `Query(default=None)` sentinel object itself in the parameter
        # instead of None. Real HTTP requests always resolve `against` to an
        # int or None before the handler body runs, so this branch only ever
        # fires for direct calls — normalize the sentinel to "diff against the
        # active bundle", which is exactly what omitting the query param asks
        # for. (MGR-29: kept here deliberately — a shared test helper would
        # hide the same handling in the tests while the route's ASGI behavior
        # stays identical.)
        against = None
    if against is None:
        active_summary = bundle_service.get_effective_bundle_summary()
        if active_summary is None:
            raise HTTPException(status_code=409, detail="No active bundle is available to diff against.")
        against = int(active_summary["id"])
    if against == bundle_set_id:
        raise HTTPException(status_code=400, detail="A bundle cannot be diffed against itself.")
    try:
        return bundle_service.diff_bundles(bundle_set_id, against)
    except BundleServiceError as exc:
        _not_found(exc)


@router.post("/bundles/{bundle_set_id}/activate")
async def activate_bundle(
    bundle_set_id: int,
    user: UserPrincipal = Depends(get_current_user),
) -> dict[str, Any]:
    """Activate a bundle set (rollback path), loading it before the pointer commit."""
    del user
    _settings, _state, bundle_service = _ctx()
    try:
        result = await asyncio.to_thread(bundle_service.activate_bundle, bundle_set_id)
    except BundleServiceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    # The pointer swap changes which catalog every client serves — other
    # tabs' oid-index/tree caches and trap pickers must re-sync (MGR-27).
    await broadcast_mibs(settings=_settings)
    await broadcast_stats(settings=_settings)
    return result
