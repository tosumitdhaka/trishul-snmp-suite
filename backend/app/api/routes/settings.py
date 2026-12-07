from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field

from app.core.deps import UserPrincipal, get_current_user
from app.services.app_settings import (
    AppSettingsService,
    AppSettingsServiceError,
    validate_remote_sources,
)
from app.services.realtime import broadcast_reauth_required, ws_manager
from app.services.session import SessionService, SessionServiceError
from app.services.state_store import (
    StateStore,
    _AUTO_START_SIMULATOR_KEY,
    _AUTO_START_TRAP_RECEIVER_KEY,
    _MIB_AUTO_FETCH_KEY,
    _MIB_REMOTE_SOURCES_KEY,
    get_state_store,
)

router = APIRouter()


class LoginBody(BaseModel):
    username: str = Field(..., min_length=1)
    password: str = Field(..., min_length=1)


class AuthBody(BaseModel):
    current_password: str = Field(..., min_length=1)
    username: str = Field(..., min_length=1)
    password: str = Field(..., min_length=1)


class SettingsBody(BaseModel):
    auto_start_simulator: bool = False
    auto_start_trap_receiver: bool = False
    session_timeout: int = Field(3600, ge=60, le=86400)
    mib_auto_fetch: bool = False
    mib_permissive_mode: bool = False
    mib_upload_max_files: int = Field(500, ge=1, le=2000)
    mib_upload_max_total_mb: int = Field(128, ge=1, le=512)
    mib_upload_max_file_mb: int = Field(16, ge=1, le=64)
    overview_refresh_interval_seconds: int = Field(5, ge=2, le=300)
    overview_event_limit: int = Field(8, ge=1, le=25)
    mib_remote_sources: list[str] = Field(default_factory=list)


_session_service_factory = SessionService
_app_settings_factory = AppSettingsService


def _session() -> SessionService:
    return _session_service_factory()


def _app_settings() -> AppSettingsService:
    return _app_settings_factory()


def _state() -> StateStore:
    return get_state_store()


def _session_http(exc: SessionServiceError):
    raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.post("/settings/login")
def login(body: LoginBody, request: Request = None) -> dict[str, str]:  # type: ignore[assignment]
    client_ip = (
        request.client.host
        if isinstance(request, Request) and request.client is not None
        else None
    )
    try:
        return _session().login(
            username=body.username,
            password=body.password,
            client_ip=client_ip,
        )
    except SessionServiceError as exc:
        _session_http(exc)


@router.post("/settings/logout")
async def logout(x_auth_token: str | None = Header(default=None)) -> dict[str, str]:
    try:
        result = _session().logout(token=x_auth_token)
    except SessionServiceError as exc:
        _session_http(exc)
    if x_auth_token:
        await ws_manager.close_sessions_for_token(x_auth_token)
    return result


@router.get("/settings/check")
def check_session(x_auth_token: str | None = Header(default=None)) -> dict[str, str]:
    try:
        return _session().check(token=x_auth_token)
    except SessionServiceError as exc:
        _session_http(exc)


@router.post("/settings/auth")
async def update_auth(
    body: AuthBody,
    x_auth_token: str | None = Header(default=None),
) -> dict[str, object]:
    try:
        result = _session().update_credentials(
            token=x_auth_token,
            current_password=body.current_password,
            username=body.username,
            password=body.password,
        )
    except SessionServiceError as exc:
        _session_http(exc)
    # The credential update just wiped every session row. Nudge every live WS
    # client to log out now instead of waiting for its next REST 401.
    await broadcast_reauth_required()
    return result


@router.get("/settings/app")
async def get_settings_app(
    user: UserPrincipal = Depends(get_current_user),
) -> dict[str, Any]:
    del user
    state = _state()
    app_settings = _app_settings()
    values = app_settings.get_values()
    snap = state.snapshot()
    return {
        "auto_start_simulator": bool(snap[_AUTO_START_SIMULATOR_KEY]),
        "auto_start_trap_receiver": bool(snap[_AUTO_START_TRAP_RECEIVER_KEY]),
        "session_timeout": int(values.get("session_timeout_seconds", 3600)),
        "mib_auto_fetch": bool(snap[_MIB_AUTO_FETCH_KEY]),
        "mib_permissive_mode": bool(values.get("mib_permissive_mode", False)),
        "mib_upload_max_files": int(values.get("mib_upload_max_files", 500)),
        "mib_upload_max_total_mb": int(values.get("mib_upload_max_total_mb", 128)),
        "mib_upload_max_file_mb": int(values.get("mib_upload_max_file_mb", 16)),
        "overview_refresh_interval_seconds": int(values.get("overview_refresh_interval_seconds", 5)),
        "overview_event_limit": int(values.get("overview_event_limit", 8)),
        "mib_remote_sources": list(snap[_MIB_REMOTE_SOURCES_KEY]),
        # SET-12: persist the restart-required badge across navigation by
        # re-deriving it from the SET-01 autostart-vs-runtime state on load.
        "restart_required": await _restart_required(),
    }


async def _restart_required() -> bool:
    """True when a backend restart would change autostart behavior.

    Compares the persisted autostart flags against the actual runtime state:
    a restart is required when a service would start on boot that is not
    running right now, or when a running service would be stopped by boot.
    """
    from app.services.runtime import get_runtime_service

    state = _state()
    snap = state.snapshot()
    runtime_state = await get_runtime_service().get_state()
    sim_running = bool(runtime_state["responder"]["running"])
    trap_running = bool(runtime_state["notifications"]["listener"]["running"])
    sim_flag = bool(snap[_AUTO_START_SIMULATOR_KEY])
    trap_flag = bool(snap[_AUTO_START_TRAP_RECEIVER_KEY])
    return (sim_flag != sim_running) or (trap_flag != trap_running)


@router.post("/settings/app")
async def update_settings_app(
    body: SettingsBody,
    user: UserPrincipal = Depends(get_current_user),
) -> dict[str, Any]:
    state = _state()
    app_settings = _app_settings()
    # Validate every input before persisting anything so a 400 (e.g. for
    # malformed remote sources) never leaves the other settings already saved.
    raw_sources = body.mib_remote_sources if isinstance(body.mib_remote_sources, list) else []
    normalized_sources, source_error = validate_remote_sources(raw_sources)
    if source_error is not None:
        raise HTTPException(status_code=400, detail=source_error)
    if body.mib_upload_max_file_mb > body.mib_upload_max_total_mb:
        raise HTTPException(
            status_code=400,
            detail="Per-file MIB upload size limit cannot exceed the total batch size limit.",
        )
    try:
        app_settings.update_settings(
            {
                "session_timeout_seconds": int(body.session_timeout),
                "mib_permissive_mode": bool(body.mib_permissive_mode),
                "mib_upload_max_files": int(body.mib_upload_max_files),
                "mib_upload_max_total_mb": int(body.mib_upload_max_total_mb),
                "mib_upload_max_file_mb": int(body.mib_upload_max_file_mb),
                "overview_refresh_interval_seconds": int(body.overview_refresh_interval_seconds),
                "overview_event_limit": int(body.overview_event_limit),
            }
        )
    except AppSettingsServiceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    state.set_value(_AUTO_START_SIMULATOR_KEY, bool(body.auto_start_simulator))
    state.set_value(_AUTO_START_TRAP_RECEIVER_KEY, bool(body.auto_start_trap_receiver))
    state.set_value(_MIB_AUTO_FETCH_KEY, bool(body.mib_auto_fetch))
    state.set_value(_MIB_REMOTE_SOURCES_KEY, normalized_sources)
    return await get_settings_app(user=user)


@router.get("/healthz/ui")
def shell_health_probe() -> dict[str, Any]:
    return {"status": "ok"}
