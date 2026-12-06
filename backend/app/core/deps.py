from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from fastapi import Depends, Header, HTTPException, Request
from fastapi.params import Header as _HeaderParam

from app.core.config import Settings
from app.core.events import EventBus
from app.services.session import SessionService, SessionServiceError


@dataclass(frozen=True)
class UserPrincipal:
    """Authenticated caller identity injected into route handlers."""

    id: str
    username: str
    roles: tuple[str, ...] = ("admin",)


def get_current_user(
    x_auth_token: str | None = Header(default=None, alias="X-Auth-Token"),
) -> UserPrincipal:
    """Resolve the current caller from X-Auth-Token via local SessionService.

    Override via ``app.dependency_overrides[get_current_user]`` when embedding
    inside a host application with external SSO/OIDC authentication.
    """
    token = None if isinstance(x_auth_token, _HeaderParam) else x_auth_token
    try:
        username = SessionService().require_username(token)
    except SessionServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return UserPrincipal(id=username, username=username, roles=("admin",))


def require_role(role: str) -> Callable[[UserPrincipal], UserPrincipal]:
    """Dependency factory enforcing that the authenticated user holds ``role``."""

    def _require_role(
        user: UserPrincipal = Depends(get_current_user),
    ) -> UserPrincipal:
        if role not in user.roles:
            raise HTTPException(
                status_code=403,
                detail=f"Role '{role}' is required.",
            )
        return user

    return _require_role


@dataclass
class AppContainer:
    """Application-scoped dependency container attached to ``app.state.container``."""

    settings: Settings
    runtime_service: Any
    state_store: Any
    ws_manager: Any
    event_bus: EventBus


def build_default_container() -> AppContainer:
    from app.core.config import get_settings
    from app.core.events import get_event_bus
    from app.services.realtime import ws_manager
    from app.services.runtime import get_runtime_service
    from app.services.state_store import get_state_store

    return AppContainer(
        settings=get_settings(),
        runtime_service=get_runtime_service(),
        state_store=get_state_store(),
        ws_manager=ws_manager,
        event_bus=get_event_bus(),
    )


def get_container(request: Request = None) -> AppContainer:  # type: ignore[assignment]
    """Return the AppContainer from ``app.state.container``, with direct-call fallback."""
    if request is not None:
        app = getattr(request, "app", None)
        state = getattr(app, "state", None)
        container = getattr(state, "container", None)
        if isinstance(container, AppContainer):
            return container
    return build_default_container()
