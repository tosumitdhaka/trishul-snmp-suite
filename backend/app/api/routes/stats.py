from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from app.core.deps import UserPrincipal, get_current_user
from app.services import stats_service
from app.services.history import EventHistoryService
from app.services.realtime import broadcast_stats
from app.services.state_store import get_state_store

router = APIRouter()


@router.get("/stats")
@router.get("/stats/")
async def get_stats(
    user: UserPrincipal = Depends(get_current_user),
) -> dict[str, Any]:
    del user
    from app.core.config import get_settings
    from app.services.runtime import get_runtime_service
    settings = get_settings()
    return await stats_service.get_stats(
        state=get_state_store(),
        history_service=EventHistoryService(settings),
        runtime_service=get_runtime_service(),
        settings=settings,
    )


@router.delete("/stats")
@router.delete("/stats/")
async def reset_stats(
    user: UserPrincipal = Depends(get_current_user),
) -> dict[str, str]:
    del user
    from app.core.config import get_settings
    from app.services.runtime import get_runtime_service
    settings = get_settings()
    result = await stats_service.reset_stats(
        state=get_state_store(),
        history_service=EventHistoryService(settings),
        runtime_service=get_runtime_service(),
    )
    await broadcast_stats(settings=settings)
    return result
