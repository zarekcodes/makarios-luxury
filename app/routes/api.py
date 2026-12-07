"""JSON routes, mounted under /api. For health checks and any non-browser clients."""

import hmac
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from app.config import Settings, get_settings

router = APIRouter(tags=["api"])


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/metrics", include_in_schema=False)
def metrics(
    settings: Annotated[Settings, Depends(get_settings)],
    authorization: Annotated[str, Header()] = "",
) -> Response:
    """The app's counters and timers, in the text format Prometheus scrapes.

    Off (404, as if there were no such page) unless MAKARIOS_METRICS_TOKEN is
    set, and then only for a request that sends it as `Authorization: Bearer
    <token>`. The comparison takes the same time however much of the token is
    right, so it can't be guessed a character at a time.

    The numbers live in the app's memory: they count from the last restart,
    and each deploy starts them again at 0.
    """
    token = settings.metrics_token
    if not token:
        raise HTTPException(status_code=404)
    if not hmac.compare_digest(authorization.encode(), f"Bearer {token}".encode()):
        raise HTTPException(status_code=401, headers={"WWW-Authenticate": "Bearer"})
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
