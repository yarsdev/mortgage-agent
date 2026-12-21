from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.deps import DbDep, SettingsDep

router = APIRouter(prefix="/health", tags=["health"])


@router.get("/live")
async def live() -> dict[str, str]:
    return {"status": "ok"}


@router.get(
    "/ready",
    responses={503: {"description": "Database is unavailable"}},
)
async def ready(settings: SettingsDep, database: DbDep) -> JSONResponse:
    if await database.ping(settings.db_ready_timeout_s):
        return JSONResponse({"status": "ok"})
    return JSONResponse({"status": "unavailable"}, status_code=503)
