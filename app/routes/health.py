from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.core.config import Settings
from app.db.pool import Database

router = APIRouter(prefix="/health", tags=["health"])


@router.get("/live")
async def live() -> dict[str, str]:
    return {"status": "ok"}


@router.get(
    "/ready",
    responses={503: {"description": "Database is unavailable"}},
)
async def ready(request: Request) -> JSONResponse:
    settings: Settings = request.app.state.settings
    database: Database = request.app.state.db

    if await database.ping(settings.db_ready_timeout_s):
        return JSONResponse({"status": "ok"})
    return JSONResponse({"status": "unavailable"}, status_code=503)
