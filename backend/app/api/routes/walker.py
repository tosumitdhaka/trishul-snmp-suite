from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.core.deps import UserPrincipal, get_current_user
from app.services import walker_service
from app.services.state_store import get_state_store
from app.services.walker_service import WalkerError

router = APIRouter()


class WalkBody(BaseModel):
    target: str = Field(..., min_length=1)
    port: int = Field(161, ge=1, le=65535)
    community: str = Field("public", min_length=1)
    oid: str = Field(..., min_length=1)
    parse: bool = True
    use_mibs: bool = True
    json_format: str = Field("flat", min_length=1)
    timeout_ms: int = Field(2000, ge=500, le=10000)
    retries: int = Field(1, ge=0, le=5)
    bulk: bool = True
    max_repetitions: int = Field(10, ge=1, le=50)


@router.post("/walk/execute")
async def execute_walk(
    body: WalkBody,
    user: UserPrincipal = Depends(get_current_user),
) -> dict[str, Any]:
    del user
    from app.core.config import get_settings
    from app.services.runtime import get_runtime_service
    try:
        result = await walker_service.execute(
            target=body.target,
            port=body.port,
            community=body.community,
            oid=body.oid,
            parse=body.parse,
            use_mibs=body.use_mibs,
            json_format=body.json_format,
            timeout_ms=body.timeout_ms,
            retries=body.retries,
            bulk=body.bulk,
            max_repetitions=body.max_repetitions,
            settings=get_settings(),
            state=get_state_store(),
            runtime_service=get_runtime_service(),
        )
    except WalkerError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return result
