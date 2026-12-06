from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.core.deps import UserPrincipal, get_current_user
from app.services import simulator_service
from app.services.simulator_service import SimulatorError
from app.services.state_store import get_state_store

router = APIRouter()


class SimulatorStartBody(BaseModel):
    port: int = Field(1061, ge=1, le=65535)
    community: str = Field("public", min_length=1)


def _sim_http(exc: SimulatorError):
    raise HTTPException(status_code=400, detail=str(exc)) from exc


def _ctx():
    from app.core.config import get_settings
    from app.services.runtime import get_runtime_service
    return get_settings(), get_state_store(), get_runtime_service()


@router.get("/simulator/data")
def get_simulator_data(
    user: UserPrincipal = Depends(get_current_user),
) -> dict[str, Any]:
    del user
    from app.core.config import get_settings
    return simulator_service.get_custom_data(settings=get_settings())


@router.post("/simulator/data")
async def save_simulator_data(
    body: Any = Body(...),
    user: UserPrincipal = Depends(get_current_user),
) -> dict[str, Any]:
    del user
    settings, _state, rt = _ctx()
    try:
        return await simulator_service.save_custom_data(body, settings=settings, runtime_service=rt)
    except SimulatorError as exc:
        _sim_http(exc)


@router.get("/simulator/logs")
async def get_simulator_logs(
    limit: int = Query(200, ge=1, le=200),
    user: UserPrincipal = Depends(get_current_user),
) -> dict[str, Any]:
    del user
    _s, _st, rt = _ctx()
    try:
        return await simulator_service.get_logs(limit=limit, runtime_service=rt)
    except SimulatorError as exc:
        _sim_http(exc)


@router.delete("/simulator/logs")
async def clear_simulator_logs(
    user: UserPrincipal = Depends(get_current_user),
) -> dict[str, Any]:
    del user
    _s, _st, rt = _ctx()
    try:
        return await simulator_service.clear_logs(runtime_service=rt)
    except SimulatorError as exc:
        _sim_http(exc)


@router.post("/simulator/start")
async def start_simulator(
    body: SimulatorStartBody,
    user: UserPrincipal = Depends(get_current_user),
) -> dict[str, Any]:
    del user
    settings, state, rt = _ctx()
    try:
        return await simulator_service.start(
            port=body.port, community=body.community,
            settings=settings, state=state, runtime_service=rt,
        )
    except SimulatorError as exc:
        _sim_http(exc)


@router.post("/simulator/stop")
async def stop_simulator(
    user: UserPrincipal = Depends(get_current_user),
) -> dict[str, Any]:
    del user
    settings, state, rt = _ctx()
    try:
        return await simulator_service.stop(settings=settings, state=state, runtime_service=rt)
    except SimulatorError as exc:
        _sim_http(exc)


@router.post("/simulator/restart")
async def restart_simulator(
    user: UserPrincipal = Depends(get_current_user),
) -> dict[str, Any]:
    del user
    settings, state, rt = _ctx()
    try:
        return await simulator_service.restart(settings=settings, state=state, runtime_service=rt)
    except SimulatorError as exc:
        _sim_http(exc)


@router.get("/simulator/status")
async def get_simulator_status(
    user: UserPrincipal = Depends(get_current_user),
) -> dict[str, Any]:
    del user
    _s, state, rt = _ctx()
    return await simulator_service.get_status(state=state, runtime_service=rt)
